"""Personal Multi-Market Workbench Service.

Provides:
- Persisted personal multi-market watchlist (`app_settings.personal_watchlist`)
  covering US, HK, and A-Share tickers with strict symbol normalization.
- Pure local `ZoneInfo` trading-session clocks (US / HK / CN) with zero network latency.
- Cross-market global pulse (US, HK, A-Share, Macro bellwethers) preserving
  Phase 1 VIX honesty and explicit UPPERCASE `QualityStatus`.
- Real watchlist movers/anomaly radar and upcoming earnings countdown strictly
  sourced from live quotes & persisted fundamentals (never fabricated).
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time as dt_time, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from sqlalchemy import event, text

import database
from data_gateway.gateway import gateway
from data_gateway.quality import QualityStatus
from data_gateway.symbols import (
    InvalidSymbolError,
    has_disallowed_control_or_whitespace,
    resolve_symbol_identity,
)
from database import SessionLocal, ensure_intelligence_tables, ensure_market_tables
from models.market import FundamentalSnapshotRecord
from models.setting import AppSetting
from models.trade import PortfolioHolding

logger = logging.getLogger(__name__)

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
    catalog_path = Path(__file__).resolve().with_name("default_watchlist_catalog.json")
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


_DEFAULT_SEED_TEMPLATE: Optional[List[Dict[str, Any]]] = None


def _seed_default_items() -> List[Dict[str, Any]]:
    global _DEFAULT_SEED_TEMPLATE
    now_iso = datetime.now(timezone.utc).isoformat()
    if _DEFAULT_SEED_TEMPLATE is None:
        _DEFAULT_SEED_TEMPLATE = [
            _normalize_watchlist_entry(item, now_iso=now_iso)
            for item in DEFAULT_STARTER_WATCHLIST
        ]
    return [{**item, "added_at": now_iso} for item in _DEFAULT_SEED_TEMPLATE]


def _load_watchlist_state(db: Any) -> Tuple[List[Dict[str, Any]], bool, Optional[str]]:
    """Read + normalize the persisted watchlist on an existing session (no writes, no seeding commit).

    Explicitly imported `待处理` entries are preserved instead of being dropped like arbitrary
    corrupt rows, so unresolved symbols are never silently lost on read.
    """
    row = db.query(AppSetting).filter_by(key=WATCHLIST_ROW_KEY).first()
    if row and row.value_json:
        parsed = json.loads(row.value_json)
        if isinstance(parsed, dict) and isinstance(parsed.get("items"), list):
            items: List[Dict[str, Any]] = []
            seen = set()
            for raw in parsed["items"]:
                if not isinstance(raw, dict):
                    continue
                if _looks_like_pending_entry(raw):
                    # Explicit `待处理` entries stay pending even if the raw code happens to be
                    # syntactically valid for a different market (e.g. `FANG.AU` -> US rule).
                    try:
                        entry = _normalize_pending_watchlist_entry(raw)
                    except InvalidSymbolError:
                        continue
                else:
                    try:
                        entry = _normalize_watchlist_entry(raw)
                    except InvalidSymbolError:
                        continue
                if entry["canonical_symbol"] not in seen:
                    seen.add(entry["canonical_symbol"])
                    items.append(entry)
            return items, True, parsed.get("updated_at")
    return _seed_default_items(), False, None


_WATCHLIST_CACHE_TTL_SECONDS = 300.0
PULSE_WATCHLIST_WINDOW_LIMIT = 40
PULSE_WATCHLIST_HARD_CAP = 60
_watchlist_cache_lock = threading.RLock()
_watchlist_cache: Dict[Tuple[int, str], Tuple[float, Dict[str, Any]]] = {}


def _watchlist_cache_key() -> Tuple[int, str]:
    eng = database.engine
    return (id(eng), str(getattr(eng, "url", "")))


def invalidate_watchlist_cache() -> None:
    with _watchlist_cache_lock:
        _watchlist_cache.clear()
    try:
        gateway.cache.invalidate_prefix("workbench_pulse:")
    except Exception:
        pass


def _on_watchlist_setting_mutated(_mapper: Any, _connection: Any, target: Any) -> None:
    if getattr(target, "key", None) == WATCHLIST_ROW_KEY:
        invalidate_watchlist_cache()


def _on_holding_mutated(*_args: Any, **_kwargs: Any) -> None:
    try:
        gateway.cache.invalidate_prefix("workbench_pulse:")
    except Exception:
        pass


event.listen(AppSetting, "after_insert", _on_watchlist_setting_mutated)
event.listen(AppSetting, "after_update", _on_watchlist_setting_mutated)
event.listen(AppSetting, "after_delete", _on_watchlist_setting_mutated)
event.listen(PortfolioHolding, "after_insert", _on_holding_mutated)
event.listen(PortfolioHolding, "after_update", _on_holding_mutated)
event.listen(PortfolioHolding, "after_delete", _on_holding_mutated)


def _normalize_raw_watchlist_entries(raw_items: List[Any]) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    seen = set()
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        if _looks_like_pending_entry(raw):
            try:
                entry = _normalize_pending_watchlist_entry(raw)
            except InvalidSymbolError:
                continue
        else:
            try:
                entry = _normalize_watchlist_entry(raw)
            except InvalidSymbolError:
                continue
        if entry["canonical_symbol"] not in seen:
            seen.add(entry["canonical_symbol"])
            items.append(entry)
    return items


def _load_watchlist_pg_projected_slice(
    db: Any,
    *,
    offset: int = 0,
    limit: int = PULSE_WATCHLIST_WINDOW_LIMIT,
    include_pinned: bool = False,
    hard_cap: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """Read a compact SQL/JSONB-projected slice of `personal_watchlist` on PostgreSQL.

    Avoids transferring a 380KB+ full JSON blob over WAN on first paint while
    preserving exact original ordering, total count, pending count, and pinned items.
    Strictly read-only (zero writes / zero DDL).
    """
    if getattr(database.engine.dialect, "name", "") != "postgresql":
        return None
    eff_offset = max(0, int(offset or 0))
    eff_limit = max(1, int(limit or PULSE_WATCHLIST_WINDOW_LIMIT))
    eff_cap = max(eff_limit, int(hard_cap or eff_limit))
    try:
        if include_pinned and eff_offset == 0:
            where_clause = "WHERE ord <= :win_end OR COALESCE((elem->>'pinned')::boolean, false)"
        else:
            where_clause = "WHERE ord > :win_start AND ord <= :win_end"
        sql = text(
            f"""
            WITH wl AS (
                SELECT value_json::jsonb AS doc
                FROM app_settings
                WHERE key = :wl_key
                LIMIT 1
            ),
            elems AS (
                SELECT elem, ord
                FROM wl, jsonb_array_elements(COALESCE(wl.doc->'items', '[]'::jsonb)) WITH ORDINALITY AS t(elem, ord)
            ),
            selected AS (
                SELECT
                    ord,
                    jsonb_build_object(
                        'symbol', COALESCE(elem->>'canonical_symbol', elem->>'symbol'),
                        'canonical_symbol', COALESCE(elem->>'canonical_symbol', elem->>'symbol'),
                        'name', COALESCE(elem->>'name', ''),
                        'market', elem->>'market',
                        'currency', elem->>'currency',
                        'market_timezone', elem->>'market_timezone',
                        'group', COALESCE(elem->>'group', ''),
                        'note', COALESCE(elem->>'note', ''),
                        'pinned', COALESCE((elem->>'pinned')::boolean, false),
                        'pending', COALESCE((elem->>'pending')::boolean, false),
                        'added_at', COALESCE(elem->>'added_at', ''),
                        'raw_code', elem->>'raw_code',
                        'resolution_status', elem->>'resolution_status',
                        'resolution_reason', elem->>'resolution_reason'
                    ) AS item
                FROM elems
                {where_clause}
                ORDER BY ord
                LIMIT :hard_cap
            )
            SELECT
                EXISTS(SELECT 1 FROM wl) AS row_exists,
                (SELECT count(*) FROM elems) AS total_count,
                (SELECT count(*) FROM elems WHERE COALESCE((elem->>'pending')::boolean, false)) AS pending_count,
                (SELECT doc->>'updated_at' FROM wl) AS updated_at,
                COALESCE((SELECT jsonb_agg(item ORDER BY ord) FROM selected), '[]'::jsonb)::text AS items_json
            """
        )
        row = db.execute(
            sql,
            {
                "wl_key": WATCHLIST_ROW_KEY,
                "win_start": eff_offset,
                "win_end": eff_offset + eff_limit,
                "hard_cap": eff_cap,
            },
        ).fetchone()
        if row is None or not bool(row[0]):
            seeded = _seed_default_items()
            sliced = seeded[eff_offset : eff_offset + eff_limit]
            return {
                "items": sliced,
                "count": len(seeded),
                "total_count": len(seeded),
                "loaded_count": len(sliced),
                "offset": eff_offset,
                "limit": eff_limit,
                "next_offset": eff_offset + len(sliced),
                "has_more": (eff_offset + len(sliced)) < len(seeded),
                "pending_count": 0,
                "persisted": False,
                "updated_at": None,
            }
        total_count = int(row[1] or 0)
        pending_count = int(row[2] or 0)
        updated_at = row[3]
        raw_items = json.loads(row[4] or "[]")
        items = _normalize_raw_watchlist_entries(raw_items if isinstance(raw_items, list) else [])
        next_off = min(total_count, eff_offset + eff_limit) if (include_pinned and eff_offset == 0) else min(total_count, eff_offset + len(items))
        return {
            "items": items,
            "count": total_count,
            "total_count": total_count,
            "loaded_count": len(items),
            "offset": eff_offset,
            "limit": eff_limit,
            "next_offset": next_off,
            "has_more": next_off < total_count,
            "pending_count": pending_count,
            "persisted": True,
            "updated_at": updated_at,
        }
    except Exception as exc:
        logger.debug("PostgreSQL JSONB watchlist projection fallback triggered: %s", exc)
        return None


def get_watchlist_page(offset: int = 0, limit: Optional[int] = None) -> Dict[str, Any]:
    """Return full or paginated personal watchlist preserving original order."""
    eff_offset = max(0, int(offset or 0))
    if limit is None and eff_offset == 0:
        full = get_watchlist()
        total = int(full.get("count", len(full.get("items") or [])))
        return {
            **full,
            "total_count": total,
            "loaded_count": len(full.get("items") or []),
            "offset": 0,
            "limit": None,
            "has_more": False,
        }

    # Fast path: serve slice from warm full cache without any DB roundtrip
    key = _watchlist_cache_key()
    now_mono = time.monotonic()
    with _watchlist_cache_lock:
        hit = _watchlist_cache.get(key)
        if hit is not None and hit[0] > now_mono:
            cached_full = copy.deepcopy(hit[1])
            all_items = list(cached_full.get("items") or [])
            total = len(all_items)
            sliced = all_items[eff_offset:] if limit is None else all_items[eff_offset : eff_offset + max(1, int(limit))]
            return {
                "items": sliced,
                "count": total,
                "total_count": total,
                "loaded_count": len(sliced),
                "offset": eff_offset,
                "limit": int(limit) if limit is not None else None,
                "has_more": (eff_offset + len(sliced)) < total,
                "persisted": bool(cached_full.get("persisted")),
                "updated_at": cached_full.get("updated_at"),
            }

    if limit is not None and getattr(database.engine.dialect, "name", "") == "postgresql":
        ensure_intelligence_tables()
        db = SessionLocal()
        try:
            proj = _load_watchlist_pg_projected_slice(
                db,
                offset=eff_offset,
                limit=int(limit),
                include_pinned=False,
                hard_cap=int(limit),
            )
            if proj is not None:
                return proj
        finally:
            db.close()

    full = get_watchlist()
    all_items = list(full.get("items") or [])
    total = len(all_items)
    sliced = all_items[eff_offset:] if limit is None else all_items[eff_offset : eff_offset + max(1, int(limit))]
    return {
        "items": sliced,
        "count": total,
        "total_count": total,
        "loaded_count": len(sliced),
        "offset": eff_offset,
        "limit": int(limit) if limit is not None else None,
        "has_more": (eff_offset + len(sliced)) < total,
        "persisted": bool(full.get("persisted")),
        "updated_at": full.get("updated_at"),
    }


def get_watchlist() -> Dict[str, Any]:
    """Load persisted personal multi-market watchlist (seeding defaults on first read)."""
    key = _watchlist_cache_key()
    now_mono = time.monotonic()
    with _watchlist_cache_lock:
        hit = _watchlist_cache.get(key)
        if hit is not None and hit[0] > now_mono:
            return copy.deepcopy(hit[1])

    ensure_intelligence_tables()
    db = SessionLocal()
    try:
        items, persisted, updated_at = _load_watchlist_state(db)
        result = {
            "items": items,
            "count": len(items),
            "persisted": persisted,
            "updated_at": updated_at,
        }
        with _watchlist_cache_lock:
            _watchlist_cache[key] = (
                time.monotonic() + _WATCHLIST_CACHE_TTL_SECONDS,
                copy.deepcopy(result),
            )
        return result
    except Exception as exc:
        logger.warning("Failed to load personal_watchlist: %s", exc)
        items = _seed_default_items()
        return {
            "items": items,
            "count": len(items),
            "persisted": False,
            "updated_at": None,
        }
    finally:
        db.close()


def _persist_watchlist(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    ensure_intelligence_tables()
    now_iso = datetime.now(timezone.utc).isoformat()
    payload = {"items": items, "updated_at": now_iso}
    db = SessionLocal()
    try:
        row = db.query(AppSetting).filter_by(key=WATCHLIST_ROW_KEY).first()
        serialized = json.dumps(payload, ensure_ascii=False)
        if row is None:
            db.add(AppSetting(key=WATCHLIST_ROW_KEY, value_json=serialized))
        else:
            row.value_json = serialized
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    invalidate_watchlist_cache()
    gateway.cache.invalidate_prefix("workbench_pulse:")
    return {
        "items": items,
        "count": len(items),
        "persisted": True,
        "updated_at": now_iso,
    }


def replace_watchlist(raw_items: List[Any]) -> Dict[str, Any]:
    """Validate and replace the entire personal watchlist."""
    if not isinstance(raw_items, list):
        raise ValueError("items must be a list")
    if len(raw_items) > MAX_WATCHLIST_ITEMS:
        raise ValueError(f"自选关注列表最多支持 {MAX_WATCHLIST_ITEMS} 只标的。")

    now_iso = datetime.now(timezone.utc).isoformat()
    normalized: List[Dict[str, Any]] = []
    seen = set()
    for raw in raw_items:
        if isinstance(raw, str):
            raw = {"symbol": raw}
        if not isinstance(raw, dict):
            raise InvalidSymbolError("Each watchlist entry must be a symbol string or object")
        entry = _normalize_watchlist_entry(raw, now_iso=now_iso)
        if entry["canonical_symbol"] not in seen:
            seen.add(entry["canonical_symbol"])
            normalized.append(entry)
    return _persist_watchlist(normalized)


def add_watchlist_item(
    symbol: str,
    group: Optional[str] = None,
    note: Optional[str] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any], bool]:
    """Add or update a single symbol in the personal watchlist.

    Returns `(watchlist_payload, added_entry, already_existed)`.
    """
    current = get_watchlist()["items"]
    entry = _normalize_watchlist_entry(
        {"symbol": symbol, "group": group or "", "note": note or ""}
    )
    canonical = entry["canonical_symbol"]

    for idx, existing in enumerate(current):
        if existing["canonical_symbol"] == canonical:
            if group:
                existing["group"] = group.strip()
            if note is not None:
                existing["note"] = note.strip()[:120]
            saved = _persist_watchlist(current)
            return saved, existing, True

    if len(current) >= MAX_WATCHLIST_ITEMS:
        raise ValueError(f"自选关注列表最多支持 {MAX_WATCHLIST_ITEMS} 只标的，请先移除部分标的后再添加。")

    updated = [entry, *current]
    saved = _persist_watchlist(updated)
    return saved, entry, False


def remove_watchlist_item(symbol: str) -> Tuple[Dict[str, Any], bool]:
    """Remove a symbol (accepts raw or canonical form, including imported `待处理` raw codes)."""
    raw = str(symbol or "").strip()
    try:
        canonical = resolve_symbol_identity(raw)["canonical"]
        pending_target: Optional[str] = None
    except InvalidSymbolError:
        if not raw:
            raise
        canonical = ""
        pending_target = raw.upper()
    current = get_watchlist()["items"]
    if pending_target is not None:
        remaining = [
            it
            for it in current
            if not (it.get("pending") and str(it.get("canonical_symbol") or "").upper() == pending_target)
        ]
    else:
        remaining = [it for it in current if it["canonical_symbol"] != canonical]
    removed = len(remaining) != len(current)
    if removed is False and pending_target is not None and not any(
        it.get("pending") and str(it.get("canonical_symbol") or "").upper() == pending_target for it in current
    ):
        # Unknown non-resolvable ticker: preserve the original validation error contract.
        resolve_symbol_identity(raw)
    saved = _persist_watchlist(remaining)
    return saved, removed


# ------------------------------------------------------------------
# Multi-Group Named Watchlists (persisted in app_settings, 100% additive)
# ------------------------------------------------------------------
WATCHLIST_GROUPS_ROW_KEY = "personal_watchlist_groups"


def _slugify_group_id(name: str, existing_ids: set[str]) -> str:
    import re

    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not base:
        base = "grp-" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:6]
    candidate = base[:24]
    suffix = 2
    while candidate in existing_ids or candidate == "all":
        candidate = f"{base[:20]}-{suffix}"
        suffix += 1
    return candidate


def _normalize_group_record(raw: Dict[str, Any], now_iso: Optional[str] = None) -> Optional[Dict[str, Any]]:
    gid = str(raw.get("id") or "").strip()
    name = str(raw.get("name") or "").strip()[:32]
    if not gid or not name:
        return None
    desc = str(raw.get("description") or "").strip()[:120]
    pending_hint = {
        str(s).strip().upper()
        for s in (raw.get("pending_symbols") or [])
        if isinstance(s, str) and str(s).strip()
    }
    clean_syms: List[str] = []
    seen = set()
    for s in (raw.get("symbols") or []):
        text = str(s).strip()
        try:
            canon = resolve_symbol_identity(text)["canonical"]
        except InvalidSymbolError:
            # Preserve explicitly imported 待处理 members; drop other corrupt entries as before.
            if text.upper() not in pending_hint:
                continue
            canon = text.upper()
        if canon not in seen:
            seen.add(canon)
            clean_syms.append(canon)
    capped = clean_syms[:MAX_GROUP_SYMBOLS]
    record: Dict[str, Any] = {
        "id": gid,
        "name": name,
        "description": desc,
        "symbols": capped,
        "count": len(capped),
        "updated_at": str(raw.get("updated_at") or now_iso or datetime.now(timezone.utc).isoformat()),
    }
    source_group_id = str(raw.get("source_group_id") or "").strip()
    if source_group_id:
        record["source_group_id"] = source_group_id[:32]
    source_expected = raw.get("source_expected_count")
    if isinstance(source_expected, int) and not isinstance(source_expected, bool):
        record["source_expected_count"] = source_expected
    pending_symbols = [s for s in capped if s.upper() in pending_hint]
    if pending_symbols:
        record["pending_symbols"] = pending_symbols
    return record


def _load_groups_state(db: Any) -> Tuple[List[Dict[str, Any]], bool, Optional[str]]:
    """Read + normalize persisted custom groups on an existing session (no writes)."""
    row = db.query(AppSetting).filter_by(key=WATCHLIST_GROUPS_ROW_KEY).first()
    if row and row.value_json:
        parsed = json.loads(row.value_json)
        if isinstance(parsed, dict) and isinstance(parsed.get("groups"), list):
            groups: List[Dict[str, Any]] = []
            for g in parsed["groups"]:
                if isinstance(g, dict):
                    norm = _normalize_group_record(g)
                    if norm:
                        groups.append(norm)
            return groups, True, parsed.get("updated_at")
    now_iso = datetime.now(timezone.utc).isoformat()
    seeded = [
        g
        for g in (_normalize_group_record(raw, now_iso=now_iso) for raw in DEFAULT_STARTER_GROUPS)
        if g
    ]
    return seeded, False, None


def _load_custom_groups_raw() -> Tuple[List[Dict[str, Any]], bool, Optional[str]]:
    ensure_intelligence_tables()
    db = SessionLocal()
    try:
        return _load_groups_state(db)
    except Exception as exc:
        logger.warning("Failed to load personal_watchlist_groups: %s", exc)
        now_iso = datetime.now(timezone.utc).isoformat()
        seeded = [
            g
            for g in (_normalize_group_record(raw, now_iso=now_iso) for raw in DEFAULT_STARTER_GROUPS)
            if g
        ]
        return seeded, False, None
    finally:
        db.close()


def _persist_custom_groups(groups: List[Dict[str, Any]]) -> Dict[str, Any]:
    ensure_intelligence_tables()
    now_iso = datetime.now(timezone.utc).isoformat()
    payload = {"groups": groups, "updated_at": now_iso}
    db = SessionLocal()
    try:
        row = db.query(AppSetting).filter_by(key=WATCHLIST_GROUPS_ROW_KEY).first()
        serialized = json.dumps(payload, ensure_ascii=False)
        if row is None:
            db.add(AppSetting(key=WATCHLIST_GROUPS_ROW_KEY, value_json=serialized))
        else:
            row.value_json = serialized
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    return {
        "groups": groups,
        "count": len(groups),
        "persisted": True,
        "updated_at": now_iso,
    }


def list_watchlist_groups() -> Dict[str, Any]:
    groups, persisted, updated_at = _load_custom_groups_raw()
    return {
        "groups": groups,
        "count": len(groups),
        "persisted": persisted,
        "updated_at": updated_at,
    }


def create_watchlist_group(
    *,
    name: str,
    description: str = "",
    symbols: Optional[List[str]] = None,
) -> Dict[str, Any]:
    clean_name = str(name or "").strip()[:32]
    if not clean_name:
        raise ValueError("请输入自选分组名称。")
    groups, _, _ = _load_custom_groups_raw()
    if len(groups) >= MAX_WATCHLIST_GROUPS:
        raise ValueError(f"最多支持创建 {MAX_WATCHLIST_GROUPS} 个自定义自选分组。")
    if any(g["name"].lower() == clean_name.lower() for g in groups):
        raise ValueError(f"分组「{clean_name}」已存在。")

    existing_ids = {g["id"] for g in groups}
    now_iso = datetime.now(timezone.utc).isoformat()
    norm_syms: List[str] = []
    seen = set()
    for raw_s in (symbols or []):
        canon = resolve_symbol_identity(str(raw_s))["canonical"]
        if canon not in seen:
            seen.add(canon)
            norm_syms.append(canon)

    capped = norm_syms[:MAX_GROUP_SYMBOLS]
    new_group = {
        "id": _slugify_group_id(clean_name, existing_ids),
        "name": clean_name,
        "description": str(description or "").strip()[:120],
        "symbols": capped,
        "count": len(capped),
        "updated_at": now_iso,
    }
    saved = _persist_custom_groups([*groups, new_group])
    return {"group": new_group, **saved}


def delete_watchlist_group(group_id: str) -> Tuple[Dict[str, Any], bool]:
    gid = str(group_id or "").strip()
    groups, _, _ = _load_custom_groups_raw()
    remaining = [g for g in groups if g["id"] != gid]
    removed = len(remaining) != len(groups)
    saved = _persist_custom_groups(remaining)
    return saved, removed


def add_symbol_to_group(group_id: str, symbol: str) -> Tuple[Dict[str, Any], Dict[str, Any], bool]:
    """Add a canonical symbol to a named watchlist group (and ensure it exists in personal watchlist)."""
    gid = str(group_id or "").strip()
    ident = resolve_symbol_identity(symbol)
    canonical = ident["canonical"]

    groups, _, _ = _load_custom_groups_raw()
    target: Optional[Dict[str, Any]] = None
    for g in groups:
        if g["id"] == gid:
            target = g
            break
    if target is None:
        raise KeyError(f"未找到分组 {gid!r}")

    already = canonical in target["symbols"]
    if not already:
        if len(target["symbols"]) >= MAX_GROUP_SYMBOLS:
            raise ValueError(f"单个分组最多支持 {MAX_GROUP_SYMBOLS} 只标的。")
        target["symbols"] = [canonical, *target["symbols"]]
        target["count"] = len(target["symbols"])
        target["updated_at"] = datetime.now(timezone.utc).isoformat()

    saved = _persist_custom_groups(groups)

    # Also ensure symbol is present in primary personal watchlist so quotes load automatically
    try:
        add_watchlist_item(canonical, group=target["name"])
    except Exception:
        pass

    return saved, target, already


def remove_symbol_from_group(group_id: str, symbol: str) -> Tuple[Dict[str, Any], Dict[str, Any], bool]:
    gid = str(group_id or "").strip()
    raw = str(symbol or "").strip()
    try:
        canonical: Optional[str] = resolve_symbol_identity(raw)["canonical"]
        pending_target: Optional[str] = None
    except InvalidSymbolError:
        if not raw:
            raise
        canonical = None
        pending_target = raw.upper()
    groups, _, _ = _load_custom_groups_raw()
    target: Optional[Dict[str, Any]] = None
    for g in groups:
        if g["id"] == gid:
            target = g
            break
    if target is None:
        raise KeyError(f"未找到分组 {gid!r}")

    before = len(target["symbols"])
    if canonical is not None:
        target["symbols"] = [s for s in target["symbols"] if s != canonical]
    else:
        target["symbols"] = [s for s in target["symbols"] if str(s).upper() != pending_target]
        if target.get("pending_symbols"):
            kept_pending = [
                s for s in target["pending_symbols"] if str(s).upper() != pending_target
            ]
            if kept_pending:
                target["pending_symbols"] = kept_pending
            else:
                target.pop("pending_symbols", None)
    target["count"] = len(target["symbols"])
    removed = len(target["symbols"]) != before
    if removed:
        target["updated_at"] = datetime.now(timezone.utc).isoformat()
    saved = _persist_custom_groups(groups)
    return saved, target, removed


def merge_default_watchlist_catalog() -> Dict[str, Any]:
    """Merge the full 708-stock / 19-group starter catalog into the persisted watchlist & groups.

    Preserves all existing user items and custom groups while adding any missing catalog
    symbols and thematic groups cleanly without duplicates.
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    current_wl = get_watchlist()["items"]
    existing_syms = {it["canonical_symbol"] for it in current_wl}

    added_symbols = 0
    merged_wl = list(current_wl)
    for raw in DEFAULT_STARTER_WATCHLIST:
        if len(merged_wl) >= MAX_WATCHLIST_ITEMS:
            break
        try:
            entry = _normalize_watchlist_entry(raw, now_iso=now_iso)
        except InvalidSymbolError:
            continue
        if entry["canonical_symbol"] not in existing_syms:
            existing_syms.add(entry["canonical_symbol"])
            merged_wl.append(entry)
            added_symbols += 1

    saved_wl = _persist_watchlist(merged_wl)

    current_groups, _, _ = _load_custom_groups_raw()
    by_name = {g["name"].lower(): g for g in current_groups}
    existing_ids = {g["id"] for g in current_groups}
    added_groups = 0
    updated_groups = list(current_groups)

    for raw_g in DEFAULT_STARTER_GROUPS:
        norm_g = _normalize_group_record(raw_g, now_iso=now_iso)
        if not norm_g:
            continue
        key = norm_g["name"].lower()
        if key in by_name:
            target = by_name[key]
            sym_set = set(target["symbols"])
            merged_syms = list(target["symbols"])
            for s in norm_g["symbols"]:
                if s not in sym_set and len(merged_syms) < MAX_GROUP_SYMBOLS:
                    sym_set.add(s)
                    merged_syms.append(s)
            target["symbols"] = merged_syms
            target["count"] = len(merged_syms)
            target["updated_at"] = now_iso
        elif len(updated_groups) < MAX_WATCHLIST_GROUPS:
            if norm_g["id"] in existing_ids:
                norm_g["id"] = _slugify_group_id(norm_g["name"], existing_ids)
            existing_ids.add(norm_g["id"])
            updated_groups.append(norm_g)
            by_name[key] = norm_g
            added_groups += 1

    saved_groups = _persist_custom_groups(updated_groups)
    return {
        "status": "MERGED",
        "added_symbols": added_symbols,
        "added_groups": added_groups,
        "watchlist": saved_wl,
        "groups": saved_groups,
    }


# ------------------------------------------------------------------
# Bulk Watchlist Import (QP-001 / QP-002): dry-run preview + atomic idempotent apply
# ------------------------------------------------------------------
WATCHLIST_IMPORT_RUNS_INDEX_KEY = "wl_import_runs"
WATCHLIST_IMPORT_RUN_KEY_PREFIX = "wl_import_run:"
MAX_WATCHLIST_IMPORT_RUNS = 20
DEFAULT_WATCHLIST_IMPORT_BATCH_SIZE = 100
MIN_WATCHLIST_IMPORT_BATCH_SIZE = 1
MAX_WATCHLIST_IMPORT_BATCH_SIZE = 500

# Markets / asset types the runtime can quote today. Everything else is retained as `待处理`.
_SUPPORTED_SOURCE_MARKETS = frozenset({"US", "HK", "SH", "SZ", "CN", "HAS"})
_UNSUPPORTED_INSTRUMENT_TYPES = frozenset({"option_contract", "unclassified_reference"})
_UNSUPPORTED_MAPPING_STATUSES = frozenset(
    {"needs_option_support", "needs_market_support", "needs_identity_resolution"}
)

IMPORT_STATUS_NEW = "NEW"
IMPORT_STATUS_EXISTS = "EXISTS"
IMPORT_STATUS_UNRESOLVED = "UNRESOLVED"
IMPORT_STATUS_PENDING_QUOTE = "PENDING_QUOTE_PERMISSION"
IMPORT_STATUS_INVALID = "INVALID"
IMPORT_STATUS_DUPLICATE = "DUPLICATE"

_WATCHLIST_IMPORT_LOCK = threading.Lock()


class WatchlistImportError(ValueError):
    """Raised when an import source fails validation or cannot be applied without data loss."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "INVALID_WATCHLIST_IMPORT",
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _new_import_counts() -> Dict[str, int]:
    return {
        "total": 0,
        "new": 0,
        "exists": 0,
        "unresolved": 0,
        "pending_quote_permission": 0,
        "invalid": 0,
        "duplicate": 0,
    }


def _bump_import_counts(counts: Dict[str, int], status: str) -> None:
    counts["total"] += 1
    if status == IMPORT_STATUS_NEW:
        counts["new"] += 1
    elif status == IMPORT_STATUS_EXISTS:
        counts["exists"] += 1
    elif status == IMPORT_STATUS_UNRESOLVED:
        counts["unresolved"] += 1
    elif status == IMPORT_STATUS_PENDING_QUOTE:
        counts["pending_quote_permission"] += 1
    elif status == IMPORT_STATUS_INVALID:
        counts["invalid"] += 1
    elif status == IMPORT_STATUS_DUPLICATE:
        counts["duplicate"] += 1


def _clamp_import_batch_size(raw: Any) -> int:
    try:
        size = int(raw)
    except (TypeError, ValueError):
        size = DEFAULT_WATCHLIST_IMPORT_BATCH_SIZE
    return max(MIN_WATCHLIST_IMPORT_BATCH_SIZE, min(MAX_WATCHLIST_IMPORT_BATCH_SIZE, size))


def _clean_import_text(value: Any, limit: int) -> str:
    if value is None or isinstance(value, bool):
        return ""
    return str(value).strip()[:limit]


def _clean_import_names(value: Any) -> List[str]:
    if not isinstance(value, (list, tuple)):
        return []
    out: List[str] = []
    seen = set()
    for item in value:
        text = _clean_import_text(item, 48)
        if text and text not in seen:
            seen.add(text)
            out.append(text)
    return out


def _as_import_float(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _as_import_int(value: Any, default: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _canonical_sha256(obj: Any) -> str:
    serialized = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _resolve_import_hashes(payload: Dict[str, Any], raw_bytes: Optional[bytes]) -> Dict[str, Any]:
    metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
    declared = metadata.get("source_sha256")
    return {
        "source_sha256": (
            hashlib.sha256(raw_bytes).hexdigest()
            if raw_bytes
            else _canonical_sha256({"items": payload.get("items"), "groups": payload.get("groups")})
        ),
        "source_content_sha256": _canonical_sha256(
            {"items": payload.get("items"), "groups": payload.get("groups")}
        ),
        "declared_source_sha256": (
            str(declared).strip().lower() if isinstance(declared, str) and declared.strip() else None
        ),
        "hash_mode": "raw_document_bytes" if raw_bytes else "canonical_json",
    }


def _source_identity_key(source_market: Any, source_code: Any, instrument_type: Any) -> str:
    return "|".join(
        (
            _clean_import_text(source_market, 16).upper(),
            _clean_import_text(source_code, 80).upper(),
            _clean_import_text(instrument_type, 48).lower(),
        )
    )


def _watchlist_identity_indexes(
    items: List[Dict[str, Any]],
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    by_source: Dict[str, Dict[str, Any]] = {}
    by_canonical: Dict[str, Dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        canonical = _clean_import_text(item.get("canonical_symbol") or item.get("symbol"), 80).upper()
        if canonical:
            by_canonical.setdefault(canonical, item)
        source_code = item.get("source_code")
        if source_code:
            by_source.setdefault(
                _source_identity_key(
                    item.get("source_market"), item.get("source_code"), item.get("instrument_type")
                ),
                item,
            )
    return by_source, by_canonical


def parse_longbridge_watchlist_csv(
    csv_text: str,
    *,
    source_filename: str = "longbridge_watchlist.csv",
) -> Dict[str, Any]:
    """Parse a 3-section Longbridge watchlist export CSV into the canonical import payload.

    Supports the exported layout containing:
    1) Primary deduplicated table (`原始顺序,标的代码,标的名称,市场代码,关注时价格（原币）,关注时间（北京时间）,置顶,所属自定义分组`)
    2) Group membership rows (`原始分组,分组编号,组内顺序,标的代码,标的名称,关注时价格（原币）,关注时间（北京时间）,置顶`)
    3) Optional summary reconciliation table (`原始分组,分组编号,分组类型,标的数量,置顶数量,...`)
    """
    import csv
    import io
    import re

    text = str(csv_text or "").lstrip("\ufeff").strip()
    if not text:
        raise WatchlistImportError("CSV 导入内容为空。", code="INVALID_IMPORT_SOURCE")

    reader = csv.reader(io.StringIO(text))
    section = None
    items: List[Dict[str, Any]] = []
    group_members: Dict[str, Dict[str, Any]] = {}
    group_summary: Dict[str, Dict[str, Any]] = {}
    export_date: Optional[str] = None
    declared_unique: Optional[int] = None

    def _to_float_or_none(raw: str) -> Optional[float]:
        s = (raw or "").strip()
        if not s:
            return None
        try:
            val = float(s)
            return val if val >= 0 else None
        except ValueError:
            return None

    def _to_bool_zh(raw: str) -> bool:
        return (raw or "").strip().lower() in ("是", "true", "1", "yes", "y")

    def _is_system_group_name(name: str, gid: str) -> bool:
        low = name.strip().lower()
        if low in ("all", "holdings", "us", "hk", "cn", "jp", "na", "uk", "de", "va", "au", "options"):
            return True
        try:
            if int(gid) < 0:
                return True
        except (TypeError, ValueError):
            pass
        return False

    for row in reader:
        if not row or not any(str(cell).strip() for cell in row):
            continue
        first = str(row[0]).strip()
        second = str(row[1]).strip() if len(row) > 1 else ""
        third = str(row[2]).strip() if len(row) > 2 else ""

        if first == "原始顺序" and second == "标的代码":
            section = "items"
            continue
        if first == "原始分组" and second == "分组编号" and third == "组内顺序":
            section = "memberships"
            continue
        if first == "原始分组" and second == "分组编号" and third == "分组类型":
            section = "summary"
            if len(row) >= 8 and str(row[6]).strip().startswith("导出日期"):
                export_date = str(row[7]).strip() or None
            continue

        if section == "items":
            if len(row) < 4:
                continue
            code = second
            if not code:
                continue
            rank_val = _as_import_int(first, len(items) + 1)
            name = third
            mkt = str(row[3]).strip().upper()
            upper_code = code.upper()
            if mkt == "CN":
                if upper_code.endswith((".SH", ".SS")):
                    mkt = "SH"
                elif upper_code.endswith(".SZ"):
                    mkt = "SZ"
            canonical_candidate: Optional[str] = None
            instrument_type_hint = ""
            mapping_status = ""
            if re.match(r"^(CP|IN)\d{5}(\.[A-Z]+)?$", upper_code):
                instrument_type_hint = "proprietary_index"
                mapping_status = "needs_identity_resolution"
            elif mkt == "HAS" and upper_code.endswith("USD.HAS"):
                base_coin = upper_code[: -len("USD.HAS")]
                if base_coin and base_coin.isalnum():
                    canonical_candidate = f"{base_coin}-USD"
                    instrument_type_hint = "crypto_spot"
            followed_price = _to_float_or_none(row[4] if len(row) > 4 else "")
            followed_at = (str(row[5]).strip() if len(row) > 5 else "") or None
            pinned = _to_bool_zh(row[6] if len(row) > 6 else "")
            raw_cg = str(row[7]).strip() if len(row) > 7 else ""
            custom_groups = [g.strip() for g in raw_cg.replace(";", "；").split("；") if g.strip()]
            items.append(
                {
                    "source_rank": rank_val,
                    "source_code": code,
                    "source_name": name,
                    "source_market": mkt,
                    **({"canonical_candidate": canonical_candidate} if canonical_candidate else {}),
                    **({"instrument_type_hint": instrument_type_hint} if instrument_type_hint else {}),
                    **({"mapping_status": mapping_status} if mapping_status else {}),
                    "followed_price_original_currency": followed_price,
                    "followed_at_beijing": followed_at,
                    "pinned": pinned,
                    "custom_groups": custom_groups,
                    "system_groups": [],
                }
            )
        elif section == "memberships":
            if len(row) < 4:
                continue
            gname = first
            gid = second
            group_rank = _as_import_int(third, 0)
            code = str(row[3]).strip()
            if not gname or not code:
                continue
            mname = str(row[4]).strip() if len(row) > 4 else ""
            mpinned = _to_bool_zh(row[7] if len(row) > 7 else "")
            gtype = "system" if _is_system_group_name(gname, gid) else "custom"
            entry = group_members.setdefault(
                gname,
                {
                    "name": gname,
                    "source_group_id": gid,
                    "type": gtype,
                    "members": [],
                },
            )
            entry["members"].append(
                {
                    "source_code": code,
                    "group_rank": group_rank,
                    "source_name": mname,
                    "pinned": mpinned,
                }
            )
        elif section == "summary":
            if len(row) >= 4 and first:
                gname = first
                gid = second
                gtype_zh = third
                expected_cnt = _as_import_int(row[3], 0)
                gtype = "system" if ("系统" in gtype_zh or _is_system_group_name(gname, gid)) else "custom"
                group_summary[gname] = {
                    "name": gname,
                    "source_group_id": gid,
                    "type": gtype,
                    "expected_count": expected_cnt,
                }
            if len(row) >= 8:
                meta_key = str(row[6]).strip()
                meta_val = str(row[7]).strip()
                if meta_key == "全部去重标的" and meta_val.isdigit():
                    declared_unique = int(meta_val)

    if not items:
        raise WatchlistImportError("CSV 中未解析到有效标的行。", code="INVALID_IMPORT_SOURCE")

    sys_groups_by_code: Dict[str, List[str]] = {}
    groups_out: List[Dict[str, Any]] = []
    seen_groups = set()
    for gname, meta in group_summary.items():
        seen_groups.add(gname)
        m_entry = group_members.get(gname) or {}
        members = list(m_entry.get("members") or [])
        gtype = meta["type"]
        if gtype == "system":
            for m in members:
                mcode = m["source_code"] if isinstance(m, dict) else str(m)
                sys_groups_by_code.setdefault(mcode, []).append(gname)
        groups_out.append(
            {
                "name": gname,
                "source_group_id": meta["source_group_id"],
                "type": gtype,
                "expected_count": meta["expected_count"],
                "members": members,
            }
        )
    for gname, m_entry in group_members.items():
        if gname in seen_groups:
            continue
        gtype = m_entry["type"]
        members = list(m_entry.get("members") or [])
        if gtype == "system":
            for m in members:
                mcode = m["source_code"] if isinstance(m, dict) else str(m)
                sys_groups_by_code.setdefault(mcode, []).append(gname)
        groups_out.append(
            {
                "name": gname,
                "source_group_id": m_entry["source_group_id"],
                "type": gtype,
                "expected_count": len(members),
                "members": members,
            }
        )

    for item in items:
        item["system_groups"] = sys_groups_by_code.get(item["source_code"], [])

    return {
        "metadata": {
            "source_filename": source_filename,
            "source_format": "longbridge_csv",
            "export_date_beijing": export_date,
            "unique_source_items": declared_unique or len(items),
        },
        "items": items,
        "groups": groups_out,
    }


def _xlsx_col_ref_to_idx(cell_ref: str) -> int:
    col = 0
    for ch in cell_ref:
        if ch.isalpha():
            col = col * 26 + (ord(ch.upper()) - ord("A") + 1)
        else:
            break
    return max(col - 1, 0)


def parse_longbridge_watchlist_xlsx_bytes(
    xlsx_bytes: bytes,
    *,
    source_filename: str = "longbridge_watchlist.xlsx",
) -> Dict[str, Any]:
    """Parse a 3-sheet Longbridge watchlist `.xlsx` export into the canonical import payload."""
    import csv
    import io
    import re
    import xml.etree.ElementTree as ET
    import zipfile

    if not xlsx_bytes:
        raise WatchlistImportError("XLSX 导入内容为空。", code="INVALID_IMPORT_SOURCE")

    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    try:
        zf = zipfile.ZipFile(io.BytesIO(xlsx_bytes))
    except zipfile.BadZipFile as exc:
        raise WatchlistImportError("无效的 XLSX 压缩包格式。", code="INVALID_IMPORT_SOURCE") from exc

    with zf:
        sst: List[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            sst_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            sst = ["".join(si.itertext()) for si in sst_root.findall("m:si", ns)]

        sheet_paths = sorted(
            name
            for name in zf.namelist()
            if name.startswith("xl/worksheets/sheet") and name.endswith(".xml")
        )
        if not sheet_paths:
            raise WatchlistImportError("XLSX 中未找到工作表。", code="INVALID_IMPORT_SOURCE")

        buf = io.StringIO()
        writer = csv.writer(buf)
        for sp in sheet_paths:
            root = ET.fromstring(zf.read(sp))
            for row_el in root.findall(".//m:row", ns):
                cells = row_el.findall("m:c", ns)
                if not cells:
                    continue
                row_vals: Dict[int, str] = {}
                max_idx = 0
                for c in cells:
                    ref = c.attrib.get("r") or ""
                    idx = _xlsx_col_ref_to_idx(ref) if ref else len(row_vals)
                    max_idx = max(max_idx, idx)
                    ctype = c.attrib.get("t")
                    if ctype == "s":
                        v = c.find("m:v", ns)
                        val = sst[int(v.text)] if v is not None and v.text and v.text.isdigit() else ""
                    elif ctype == "inlineStr":
                        val = "".join(c.itertext())
                    else:
                        v = c.find("m:v", ns)
                        val = (v.text or "") if v is not None else ""
                    row_vals[idx] = val
                writer.writerow([row_vals.get(i, "") for i in range(max_idx + 1)])

    parsed = parse_longbridge_watchlist_csv(buf.getvalue(), source_filename=source_filename)
    parsed["metadata"]["source_format"] = "longbridge_xlsx"
    return parsed


def _normalize_import_payload(payload: Any) -> Dict[str, Any]:
    if isinstance(payload, dict) and not payload.get("items"):
        if isinstance(payload.get("xlsx_base64"), str) and payload["xlsx_base64"].strip():
            import base64

            try:
                raw_bytes = base64.b64decode(payload["xlsx_base64"].strip(), validate=True)
            except Exception as exc:
                raise WatchlistImportError("xlsx_base64 解码失败。", code="INVALID_IMPORT_SOURCE") from exc
            return parse_longbridge_watchlist_xlsx_bytes(
                raw_bytes,
                source_filename=str(payload.get("source_filename") or "longbridge_watchlist.xlsx"),
            )
        if isinstance(payload.get("csv_text"), str):
            return parse_longbridge_watchlist_csv(
                payload["csv_text"],
                source_filename=str(payload.get("source_filename") or "longbridge_watchlist.csv"),
            )
    return payload


def _validate_import_source(payload: Any) -> Tuple[Dict[str, Any], List[Any], List[Any]]:
    if not isinstance(payload, dict):
        raise WatchlistImportError("导入文件必须是 JSON 对象。", code="INVALID_IMPORT_SOURCE")
    raw_items = payload.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raise WatchlistImportError("导入文件缺少 items 列表或列表为空。", code="INVALID_IMPORT_SOURCE")
    raw_groups = payload.get("groups")
    if raw_groups is None:
        raw_groups = []
    if not isinstance(raw_groups, list):
        raise WatchlistImportError("导入文件的 groups 必须是列表。", code="INVALID_IMPORT_SOURCE")
    metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
    declared_total = metadata.get("unique_source_items")
    if isinstance(declared_total, int) and not isinstance(declared_total, bool):
        if declared_total > 0 and declared_total != len(raw_items):
            raise WatchlistImportError(
                f"导入文件自述 {declared_total} 条源身份，实际 items 为 {len(raw_items)} 条，已拒绝以避免导入不完整。",
                code="IMPORT_SOURCE_COUNT_MISMATCH",
                details={"declared": declared_total, "actual": len(raw_items)},
            )
    return metadata, raw_items, raw_groups


def _build_import_group_plan(
    *,
    raw_groups: List[Any],
    current_groups: List[Dict[str, Any]],
    code_to_record: Dict[str, Dict[str, Any]],
    derived_all_count: int,
    batch_size: int,
    now_iso: str,
) -> Dict[str, Any]:
    merged_groups: List[Dict[str, Any]] = [dict(g) for g in current_groups]
    merged_groups = [
        {**g, "symbols": list(g.get("symbols") or []), **({"pending_symbols": list(g.get("pending_symbols") or [])} if g.get("pending_symbols") else {})}
        for g in merged_groups
    ]
    existing_by_source_gid: Dict[str, Dict[str, Any]] = {
        str(g.get("source_group_id")).strip(): g
        for g in merged_groups
        if str(g.get("source_group_id") or "").strip()
    }
    existing_by_name: Dict[str, Dict[str, Any]] = {
        str(g.get("name") or "").strip().lower(): g for g in merged_groups
    }
    existing_ids = {str(g.get("id") or "") for g in merged_groups}

    group_plans: List[Dict[str, Any]] = []
    system_group_reconciliation: List[Dict[str, Any]] = []
    issues: List[Dict[str, Any]] = []
    created = 0
    merged_count = 0
    rebuilt_count = 0
    unchanged = 0
    added_memberships = 0
    custom_members_tracked = 0
    system_members_tracked = 0
    source_membership_records = 0

    for group_index, raw_group in enumerate(raw_groups):
        if not isinstance(raw_group, dict):
            issues.append(
                {
                    "scope": "groups",
                    "kind": "invalid_group_row",
                    "group_index": group_index,
                    "reason_zh": "分组条目不是 JSON 对象，已跳过但记录在此。",
                }
            )
            continue
        group_type = _clean_import_text(raw_group.get("type"), 16).lower() or "custom"
        group_name = _clean_import_text(raw_group.get("name"), 32)
        source_group_id = _clean_import_text(raw_group.get("source_group_id"), 32)
        raw_members = raw_group.get("members") if isinstance(raw_group.get("members"), list) else []
        source_membership_records += len(raw_members)
        expected_count = _as_import_int(raw_group.get("expected_count"), len(raw_members))

        member_symbols: List[str] = []
        member_pending: List[str] = []
        member_seen = set()
        member_records = 0
        member_issues: List[Dict[str, Any]] = []
        for member_index, member in enumerate(raw_members):
            if not isinstance(member, dict):
                member_issues.append(
                    {
                        "kind": "invalid_member_row",
                        "member_index": member_index,
                        "reason_zh": "分组成员行不是 JSON 对象，已记录未计入。",
                    }
                )
                continue
            member_code = _clean_import_text(member.get("source_code"), 80)
            if not member_code:
                member_issues.append(
                    {
                        "kind": "missing_member_source_code",
                        "member_index": member_index,
                        "reason_zh": "分组成员缺少 source_code，已记录未计入。",
                    }
                )
                continue
            record = code_to_record.get(member_code.upper())
            if record is None:
                member_issues.append(
                    {
                        "kind": "dangling_member",
                        "source_code": member_code,
                        "member_index": member_index,
                        "reason_zh": f"分组成员 {member_code} 在 items 中不存在，已记录未计入。",
                    }
                )
                continue
            member_records += 1
            symbol = str(record.get("symbol") or "").strip()
            if not symbol:
                continue
            key = symbol.upper()
            if key in member_seen:
                continue
            member_seen.add(key)
            member_symbols.append(symbol)
            if record.get("pending"):
                member_pending.append(symbol)
        if member_issues:
            issues.extend(
                {**issue, "group_name": group_name, "source_group_id": source_group_id}
                for issue in member_issues
            )

        if group_type != "custom":
            system_members_tracked += member_records
            system_group_reconciliation.append(
                {
                    "source_group_id": source_group_id,
                    "name": group_name,
                    "type": "system",
                    "expected_count": expected_count,
                    "member_records": member_records,
                    "unique_members": len(member_symbols),
                    "matches_expected": expected_count == member_records,
                    "runtime_effect": "reconciliation_only",
                }
            )
            continue

        custom_members_tracked += member_records
        matched: Optional[Dict[str, Any]] = None
        if source_group_id and source_group_id in existing_by_source_gid:
            matched = existing_by_source_gid[source_group_id]
        elif group_name and group_name.lower() in existing_by_name:
            matched = existing_by_name[group_name.lower()]

        if matched is not None:
            existing_symbols = [str(s).strip() for s in (matched.get("symbols") or []) if str(s).strip()]
            existing_pending = {
                str(s).strip().upper() for s in (matched.get("pending_symbols") or []) if str(s).strip()
            }
            existing_symbol_keys = {s.upper() for s in existing_symbols}
            new_members = [s for s in member_symbols if s.upper() not in existing_symbol_keys]
            # A built-in catalog group (never user-authored, no source_group_id yet) is rebuilt
            # exactly from the source so imported membership is neither inflated nor shortened.
            rebuild_exact = not str(matched.get("source_group_id") or "").strip() and str(
                matched.get("id") or ""
            ).strip() in BUILTIN_DEFAULT_GROUP_IDS
            if rebuild_exact:
                combined_symbols = list(member_symbols)
                combined_pending = sorted({s.upper() for s in member_pending})
                changed = combined_symbols != existing_symbols
                action = "REBUILT" if changed else "UNCHANGED"
                dropped_members = [
                    s for s in existing_symbols if s.upper() not in {m.upper() for m in member_symbols}
                ]
                preserved_members: List[str] = []
            else:
                combined_symbols = [*existing_symbols, *new_members]
                combined_pending = sorted(existing_pending | {s.upper() for s in member_pending})
                changed = bool(new_members)
                action = "MERGED" if changed else "UNCHANGED"
                dropped_members = []
                preserved_members = [
                    s for s in existing_symbols if s.upper() not in {m.upper() for m in member_symbols}
                ]
            if len(combined_symbols) > MAX_GROUP_SYMBOLS:
                raise WatchlistImportError(
                    f"分组「{group_name}」合并后达到 {len(combined_symbols)} 只，超过单组上限 {MAX_GROUP_SYMBOLS}；已中止导入以免截断。",
                    code="IMPORT_GROUP_SYMBOL_LIMIT",
                    details={"group": group_name, "count": len(combined_symbols)},
                )
            updated_group = dict(matched)
            updated_group["symbols"] = combined_symbols
            updated_group["count"] = len(combined_symbols)
            if combined_pending:
                updated_group["pending_symbols"] = [
                    s for s in combined_symbols if s.upper() in set(combined_pending)
                ]
            elif "pending_symbols" in updated_group:
                updated_group.pop("pending_symbols", None)
            if source_group_id:
                updated_group["source_group_id"] = source_group_id
            updated_group["source_expected_count"] = expected_count
            if changed:
                updated_group["updated_at"] = now_iso
                added_memberships += len(combined_symbols) if rebuild_exact else len(new_members)
            group_plans.append(
                {
                    "id": updated_group.get("id"),
                    "name": updated_group.get("name") or group_name,
                    "source_group_id": source_group_id,
                    "action": action,
                    "rebuild_exact": rebuild_exact,
                    "source_expected_count": expected_count,
                    "source_member_records": member_records,
                    "result_count": len(combined_symbols),
                    "added_members": combined_symbols if rebuild_exact else new_members,
                    "preserved_existing_members": preserved_members,
                    "dropped_builtin_members": dropped_members,
                    "symbols": combined_symbols,
                }
            )
            replaced = False
            for idx, group in enumerate(merged_groups):
                if group.get("id") == matched.get("id"):
                    merged_groups[idx] = updated_group
                    replaced = True
                    break
            if not replaced:
                merged_groups.append(updated_group)
            updated_source_gid = str(updated_group.get("source_group_id") or "").strip()
            if updated_source_gid:
                existing_by_source_gid[updated_source_gid] = updated_group
            updated_name = str(updated_group.get("name") or "").strip()
            if updated_name:
                existing_by_name[updated_name.lower()] = updated_group
            if changed:
                if rebuild_exact:
                    rebuilt_count += 1
                else:
                    merged_count += 1
            else:
                unchanged += 1
            continue

        if not group_name:
            issues.append(
                {
                    "scope": "groups",
                    "kind": "missing_group_name",
                    "source_group_id": source_group_id,
                    "reason_zh": "自定义分组缺少名称，已记录但未创建。",
                }
            )
            continue
        if len(merged_groups) >= MAX_WATCHLIST_GROUPS:
            raise WatchlistImportError(
                f"自定义分组数量将达到上限 {MAX_WATCHLIST_GROUPS}，已中止导入以免丢组。",
                code="IMPORT_GROUP_LIMIT",
                details={"existing_groups": len(merged_groups), "incoming_group": group_name},
            )
        new_group_id = ""
        if source_group_id:
            candidate_id = f"lb-{source_group_id}"
            if candidate_id not in existing_ids:
                new_group_id = candidate_id
        if not new_group_id:
            new_group_id = _slugify_group_id(group_name, existing_ids)
        existing_ids.add(new_group_id)
        new_group: Dict[str, Any] = {
            "id": new_group_id,
            "name": group_name,
            "description": f"从个人自选源清单导入的主题分组（源文件记录 {expected_count} 只）",
            "symbols": member_symbols,
            "count": len(member_symbols),
            "updated_at": now_iso,
            "source_group_id": source_group_id,
            "source_expected_count": expected_count,
        }
        if member_pending:
            new_group["pending_symbols"] = member_pending
        merged_groups.append(new_group)
        if source_group_id:
            existing_by_source_gid[source_group_id] = new_group
        existing_by_name[group_name.lower()] = new_group
        created += 1
        added_memberships += len(member_symbols)
        group_plans.append(
            {
                "id": new_group_id,
                "name": group_name,
                "source_group_id": source_group_id,
                "action": "CREATED",
                "source_expected_count": expected_count,
                "source_member_records": member_records,
                "result_count": len(member_symbols),
                "added_members": member_symbols,
                "preserved_existing_members": [],
                "symbols": member_symbols,
            }
        )

    if len(merged_groups) > MAX_WATCHLIST_GROUPS:
        raise WatchlistImportError(
            f"自定义分组数量 {len(merged_groups)} 超过上限 {MAX_WATCHLIST_GROUPS}，已中止导入。",
            code="IMPORT_GROUP_LIMIT",
        )

    summary = {
        "custom_groups_total": len(group_plans),
        "custom_groups_created": created,
        "custom_groups_merged": merged_count,
        "custom_groups_rebuilt": rebuilt_count,
        "custom_groups_unchanged": unchanged,
        "custom_groups_preserved": len(merged_groups) - len(group_plans),
        "custom_members_tracked": custom_members_tracked,
        "custom_memberships_added": added_memberships,
        "system_groups_total": len(system_group_reconciliation),
        "system_members_tracked": system_members_tracked,
        "membership_records_tracked": custom_members_tracked + system_members_tracked,
        "source_membership_records": source_membership_records,
        "derived_all_members": derived_all_count,
        "merged_group_count": len(merged_groups),
        "group_plans": group_plans,
        "system_groups": system_group_reconciliation,
        "issues": issues,
        "batch_size": batch_size,
    }
    return {"summary": summary, "merged_groups": merged_groups}


def _build_import_plan(
    payload: Dict[str, Any],
    current_items: List[Dict[str, Any]],
    current_groups: List[Dict[str, Any]],
    *,
    batch_size: int,
    raw_bytes: Optional[bytes] = None,
    now_iso: Optional[str] = None,
) -> Dict[str, Any]:
    metadata, raw_items, raw_groups = _validate_import_source(payload)
    now = now_iso or datetime.now(timezone.utc).isoformat()
    hashes = _resolve_import_hashes(payload, raw_bytes)
    by_source, by_canonical = _watchlist_identity_indexes(current_items)
    before_items_json = json.dumps(current_items, ensure_ascii=False, sort_keys=True)
    before_groups_json = json.dumps(current_groups, ensure_ascii=False, sort_keys=True)

    counts = _new_import_counts()
    item_records: List[Dict[str, Any]] = []
    new_entries: List[Tuple[int, int, Dict[str, Any]]] = []
    seen_source_ranks: Dict[str, int] = {}
    item_records_by_code: Dict[str, Dict[str, Any]] = {}
    warnings: List[str] = []
    issues: List[Dict[str, Any]] = []
    existing_mutated = False

    for ordinal, raw in enumerate(raw_items):
        if not isinstance(raw, dict):
            record = {
                "ordinal": ordinal,
                "source_rank": ordinal + 1,
                "source_code": "",
                "source_market": "",
                "instrument_type": "",
                "mapping_status": "",
                "canonical": None,
                "name": "",
                "status": IMPORT_STATUS_INVALID,
                "reason_zh": "条目不是 JSON 对象，无法建立身份；已记录在导入日志中。",
                "quote_eligible": False,
            }
            _bump_import_counts(counts, IMPORT_STATUS_INVALID)
            item_records.append(record)
            issues.append({"scope": "items", "kind": "invalid_row", "ordinal": ordinal, "reason_zh": record["reason_zh"]})
            continue

        source_rank = _as_import_int(raw.get("source_rank"), ordinal + 1)
        source_code = _clean_import_text(raw.get("source_code"), 80)
        source_market = _clean_import_text(raw.get("source_market"), 16).upper()
        instrument_type = _clean_import_text(
            raw.get("instrument_type_hint") or raw.get("instrument_type"), 48
        )
        mapping_status = _clean_import_text(raw.get("mapping_status"), 64)
        source_name = _clean_import_text(raw.get("source_name"), 80)
        canonical_candidate = _clean_import_text(raw.get("canonical_candidate"), 80)
        pinned = bool(raw.get("pinned", False))
        custom_groups = _clean_import_names(raw.get("custom_groups"))
        system_groups = _clean_import_names(raw.get("system_groups"))
        coverage = raw.get("coverage_exact_candidate")
        coverage = coverage if isinstance(coverage, dict) else {}
        quote_covered = coverage.get("quotes") if isinstance(coverage.get("quotes"), bool) else None
        followed_price = _as_import_float(raw.get("followed_price_original_currency"))
        followed_at = _clean_import_text(raw.get("followed_at_beijing"), 48)

        record: Dict[str, Any] = {
            "ordinal": ordinal,
            "source_rank": source_rank,
            "source_code": source_code,
            "source_market": source_market,
            "instrument_type": instrument_type,
            "mapping_status": mapping_status,
            "canonical": None,
            "name": source_name,
            "pinned": pinned,
            "custom_groups": custom_groups,
            "system_groups": system_groups,
            "followed_price_original_currency": followed_price,
            "followed_at_beijing": followed_at,
            "quote_eligible": bool(quote_covered) if quote_covered is not None else None,
        }

        if not source_code:
            record["status"] = IMPORT_STATUS_INVALID
            record["reason_zh"] = "缺少源代码（source_code），无法建立身份；已记录在导入日志中。"
            _bump_import_counts(counts, IMPORT_STATUS_INVALID)
            item_records.append(record)
            issues.append(
                {
                    "scope": "items",
                    "kind": "missing_source_code",
                    "source_rank": source_rank,
                    "reason_zh": record["reason_zh"],
                }
            )
            continue

        source_key = _source_identity_key(source_market, source_code, instrument_type)
        if source_key in seen_source_ranks:
            record["status"] = IMPORT_STATUS_DUPLICATE
            record["reason_zh"] = (
                f"源文件内重复的源身份 {source_code}（首次出现在第 {seen_source_ranks[source_key]} 条），"
                "本次未重复建条目；已记录在导入日志中。"
            )
            _bump_import_counts(counts, IMPORT_STATUS_DUPLICATE)
            item_records.append(record)
            issues.append(
                {
                    "scope": "items",
                    "kind": "duplicate_source_identity",
                    "source_code": source_code,
                    "source_rank": source_rank,
                    "first_seen_rank": seen_source_ranks[source_key],
                    "reason_zh": record["reason_zh"],
                }
            )
            continue
        seen_source_ranks[source_key] = source_rank

        asset_supported = (
            source_market in _SUPPORTED_SOURCE_MARKETS
            and instrument_type not in _UNSUPPORTED_INSTRUMENT_TYPES
            and mapping_status not in _UNSUPPORTED_MAPPING_STATUSES
        )
        canonical: Optional[str] = None
        resolve_error: Optional[BaseException] = None
        if asset_supported:
            for candidate_text in (canonical_candidate, source_code):
                if not candidate_text:
                    continue
                try:
                    canonical = resolve_symbol_identity(candidate_text)["canonical"]
                    break
                except InvalidSymbolError as exc:
                    resolve_error = exc
                    continue
        record["canonical"] = canonical
        record["asset_supported"] = asset_supported

        existing = by_source.get(source_key)
        if existing is None and canonical:
            existing = by_canonical.get(canonical.upper())

        if existing is not None:
            record["status"] = IMPORT_STATUS_EXISTS
            record["reason_zh"] = "身份已存在，未新增条目；仅补充分组与来源标签，用户手写字段保持不变。"
            record["existing_symbol"] = _clean_import_text(
                existing.get("canonical_symbol") or existing.get("symbol"), 80
            )
            _bump_import_counts(counts, IMPORT_STATUS_EXISTS)
            item_records.append(record)
            item_records_by_code.setdefault(source_code.upper(), record)
            # Attach provenance to the user's existing entry without touching manual fields.
            for field, value in (
                ("source_code", source_code),
                ("source_market", source_market),
                ("instrument_type", instrument_type),
                ("mapping_status", mapping_status),
                ("source_rank", source_rank),
                ("followed_price_original_currency", followed_price),
                ("followed_at_beijing", followed_at),
                ("followed_price_is_historical", True if followed_price is not None else None),
                ("quote_eligible", record["quote_eligible"]),
                ("source_groups", custom_groups),
                ("system_groups", system_groups),
            ):
                if value in (None, "", []):
                    continue
                if field not in existing:
                    existing[field] = value
                    existing_mutated = True
            # Restore the user's pinned flags from the source export (QP-002: keep the 9 pins).
            # Never clear a pin the user set locally, and never touch note / group / name / added_at.
            if pinned and existing.get("pinned") is not True:
                existing["pinned"] = True
                existing_mutated = True
            record["symbol"] = _clean_import_text(
                existing.get("canonical_symbol") or existing.get("symbol"), 80
            )
            continue

        if canonical is None:
            record["status"] = IMPORT_STATUS_UNRESOLVED
            record["reason_zh"] = _pending_reason_zh(
                mapping_status=mapping_status,
                instrument_type=instrument_type,
                source_market=source_market,
                resolve_error=resolve_error,
            )
            _bump_import_counts(counts, IMPORT_STATUS_UNRESOLVED)
            record["symbol"] = source_code
            record["pending"] = True
            entry = _normalize_pending_watchlist_entry(
                {
                    "source_code": source_code,
                    "source_market": source_market,
                    "source_name": source_name,
                    "instrument_type": instrument_type,
                    "mapping_status": mapping_status,
                    "source_rank": source_rank,
                    "source_groups": custom_groups,
                    "system_groups": system_groups,
                    "followed_price_original_currency": followed_price,
                    "followed_at_beijing": followed_at,
                    "followed_price_is_historical": True,
                    "quote_eligible": False,
                    "pinned": pinned,
                    "group": custom_groups[0] if custom_groups else "",
                    "pending_reason": record["reason_zh"],
                },
                now_iso=now,
            )
            entry["import_status"] = IMPORT_STATUS_UNRESOLVED
            entry["pending_reason"] = record["reason_zh"]
            new_entries.append((0 if pinned else 1, source_rank, entry))
            by_source[source_key] = entry
            item_records.append(record)
            item_records_by_code.setdefault(source_code.upper(), record)
            continue

        canonical_upper = canonical.upper()
        if quote_covered is False:
            record["status"] = IMPORT_STATUS_PENDING_QUOTE
            record["reason_zh"] = (
                f"可识别为 {canonical}，但源文件记录当前行情未覆盖（待行情权限）；"
                "仍会加入自选，行情可用前显示待补，不会伪造价格。"
            )
            _bump_import_counts(counts, IMPORT_STATUS_PENDING_QUOTE)
        else:
            record["status"] = IMPORT_STATUS_NEW
            record["reason_zh"] = f"可识别为 {canonical}，将加入自选。"
            _bump_import_counts(counts, IMPORT_STATUS_NEW)
        entry = _normalize_watchlist_entry(
            {
                "symbol": canonical,
                "name": source_name,
                "group": custom_groups[0] if custom_groups else "",
                "pinned": pinned,
                "added_at": now,
            },
            now_iso=now,
        )
        entry["source_code"] = source_code
        entry["source_market"] = source_market
        entry["instrument_type"] = instrument_type
        entry["mapping_status"] = mapping_status
        entry["source_rank"] = source_rank
        entry["followed_price_original_currency"] = followed_price
        entry["followed_at_beijing"] = followed_at
        entry["followed_price_is_historical"] = True
        entry["quote_eligible"] = record["quote_eligible"] if record["quote_eligible"] is not None else True
        entry["source_groups"] = custom_groups
        entry["system_groups"] = system_groups
        entry["import_status"] = record["status"]
        entry["imported_at"] = now
        new_entries.append((0 if pinned else 1, source_rank, entry))
        by_source[source_key] = entry
        by_canonical[canonical_upper] = entry
        record["symbol"] = canonical
        item_records.append(record)
        item_records_by_code.setdefault(source_code.upper(), record)

    new_entries.sort(key=lambda item: (item[0], item[1]))
    new_entry_list = [entry for _, _, entry in new_entries]
    merged_items = [*current_items, *new_entry_list]
    if len(merged_items) > MAX_WATCHLIST_ITEMS:
        raise WatchlistImportError(
            f"导入后自选数量将达到 {len(merged_items)} 只，超过上限 {MAX_WATCHLIST_ITEMS}；"
            "已中止导入以免截断条目。",
            code="IMPORT_WATCHLIST_LIMIT",
            details={"resulting_count": len(merged_items), "max_items": MAX_WATCHLIST_ITEMS},
        )

    groups_plan = _build_import_group_plan(
        raw_groups=raw_groups,
        current_groups=current_groups,
        code_to_record=item_records_by_code,
        derived_all_count=counts["total"] - counts["invalid"] - counts["duplicate"],
        batch_size=batch_size,
        now_iso=now,
    )
    merged_groups = groups_plan["merged_groups"]
    groups_summary = groups_plan["summary"]

    declared_membership = metadata.get("group_membership_records")
    if isinstance(declared_membership, int) and not isinstance(declared_membership, bool):
        if declared_membership != groups_summary["source_membership_records"]:
            warnings.append(
                f"源文件自述分组关系 {declared_membership} 条，实际解析 {groups_summary['source_membership_records']} 条。"
            )
    declared_groups = metadata.get("custom_groups")
    if isinstance(declared_groups, int) and not isinstance(declared_groups, bool):
        if declared_groups != groups_summary["custom_groups_total"]:
            warnings.append(
                f"源文件自述自定义分组 {declared_groups} 个，实际解析 {groups_summary['custom_groups_total']} 个。"
            )
    declared_system_groups = metadata.get("system_groups")
    if isinstance(declared_system_groups, int) and not isinstance(declared_system_groups, bool):
        if declared_system_groups != groups_summary["system_groups_total"]:
            warnings.append(
                f"源文件自述系统分组 {declared_system_groups} 个，实际解析 {groups_summary['system_groups_total']} 个。"
            )
    declared_pinned = metadata.get("pinned")
    pinned_records = [r for r in item_records if r.get("pinned") and r.get("status") not in (IMPORT_STATUS_INVALID, IMPORT_STATUS_DUPLICATE)]
    if isinstance(declared_pinned, int) and not isinstance(declared_pinned, bool):
        if declared_pinned != len(pinned_records):
            warnings.append(
                f"源文件自述置顶 {declared_pinned} 个，实际解析 {len(pinned_records)} 个。"
            )

    pinned_order: List[str] = []
    for record in sorted(pinned_records, key=lambda r: r.get("source_rank", 0)):
        symbol = _clean_import_text(record.get("symbol") or record.get("existing_symbol") or record.get("canonical"), 80)
        if symbol:
            pinned_order.append(symbol)

    batches: List[Dict[str, Any]] = []
    for offset in range(0, len(item_records), batch_size):
        chunk = item_records[offset : offset + batch_size]
        batch_counts = _new_import_counts()
        for record in chunk:
            _bump_import_counts(batch_counts, str(record.get("status") or IMPORT_STATUS_INVALID))
        batches.append(
            {
                "index": len(batches) + 1,
                "offset": offset,
                "count": len(chunk),
                "counts": batch_counts,
            }
        )

    watchlist_changed = bool(new_entry_list) or existing_mutated
    groups_changed = json.dumps(merged_groups, ensure_ascii=False, sort_keys=True) != before_groups_json
    watchlist_result = {
        "current_count": len(current_items),
        "resulting_count": len(merged_items),
        "added": len(new_entry_list),
        "existing_matched": counts["exists"],
        "net_added": len(new_entry_list),
        "pinned_count": len(pinned_order),
        "pinned_order": pinned_order,
        "pending_entries": sum(1 for entry in new_entry_list if entry.get("pending")),
    }
    limits = {
        "max_watchlist_items": MAX_WATCHLIST_ITEMS,
        "max_watchlist_groups": MAX_WATCHLIST_GROUPS,
        "max_group_symbols": MAX_GROUP_SYMBOLS,
        "watchlist_remaining": MAX_WATCHLIST_ITEMS - len(merged_items),
        "groups_remaining": MAX_WATCHLIST_GROUPS - len(merged_groups),
    }
    if counts["invalid"] or counts["duplicate"]:
        warnings.append(
            f"有 {counts['invalid']} 条无效行、{counts['duplicate']} 条源内重复行，已逐条写入导入日志并给出原因。"
        )

    source_metadata = {
        key: metadata.get(key)
        for key in (
            "source_filename",
            "export_date_beijing",
            "audit_date_beijing",
            "unique_source_items",
            "custom_groups",
            "system_groups",
            "group_membership_records",
            "pinned",
        )
        if key in metadata
    }
    source_filename = _clean_import_text(metadata.get("source_filename"), 120)

    return {
        **hashes,
        "source_filename": source_filename,
        "source_metadata": source_metadata,
        "batch_size": batch_size,
        "batches": batches,
        "counts": counts,
        "will_add": len(new_entry_list),
        "items": item_records,
        "watchlist": watchlist_result,
        "groups": groups_summary,
        "limits": limits,
        "warnings": warnings,
        "issues": [*issues, *groups_summary.get("issues", [])],
        "merged_items": merged_items,
        "merged_groups": merged_groups,
        "watchlist_changed": watchlist_changed,
        "groups_changed": groups_changed,
        "pinned_order": pinned_order,
        "preview_before_items_json": before_items_json,
        "preview_before_groups_json": before_groups_json,
    }


def _setting_row(db: Any, key: str) -> Optional[AppSetting]:
    return db.query(AppSetting).filter_by(key=key).first()


def _upsert_setting_row(db: Any, key: str, value: Dict[str, Any]) -> None:
    row = _setting_row(db, key)
    serialized = json.dumps(value, ensure_ascii=False)
    if row is None:
        db.add(AppSetting(key=key, value_json=serialized))
    else:
        row.value_json = serialized


def _read_import_runs_index(db: Any) -> Dict[str, Any]:
    row = _setting_row(db, WATCHLIST_IMPORT_RUNS_INDEX_KEY)
    if row and row.value_json:
        try:
            parsed = json.loads(row.value_json)
        except Exception:
            parsed = None
        if isinstance(parsed, dict) and isinstance(parsed.get("runs"), list):
            return parsed
    return {"version": 1, "runs": [], "updated_at": None}


def _prune_import_run_rows(db: Any, keep_run_ids: set[str]) -> None:
    prefix = WATCHLIST_IMPORT_RUN_KEY_PREFIX
    rows = db.query(AppSetting).filter(AppSetting.key.like(f"{prefix}%")).all()
    for row in rows:
        run_id = str(row.key)[len(prefix):]
        if run_id not in keep_run_ids:
            db.delete(row)


def _new_import_run_id(source_sha256: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    return f"{stamp}-{(source_sha256 or '')[:8]}"


def _import_run_summary(
    *,
    run_id: str,
    status: str,
    plan: Dict[str, Any],
    started_at: datetime,
    finished_at: datetime,
    actor: str,
) -> Dict[str, Any]:
    duration_ms = round((finished_at - started_at).total_seconds() * 1000.0, 1)
    return {
        "run_id": run_id,
        "status": status,
        "applied": status == "APPLIED",
        "actor": actor,
        "started_at": started_at.isoformat(),
        "finished_at": finished_at.isoformat(),
        "duration_ms": duration_ms,
        "source_sha256": plan["source_sha256"],
        "source_content_sha256": plan["source_content_sha256"],
        "declared_source_sha256": plan["declared_source_sha256"],
        "hash_mode": plan["hash_mode"],
        "source_filename": plan["source_filename"],
        "source_metadata": plan["source_metadata"],
        "batch_size": plan["batch_size"],
        "batch_count": len(plan["batches"]),
        "batches": plan["batches"],
        "counts": plan["counts"],
        "will_add": plan["will_add"],
        "watchlist": plan["watchlist"],
        "groups": {
            key: value
            for key, value in plan["groups"].items()
            if key not in ("group_plans", "system_groups", "issues")
        },
        "warnings": plan["warnings"],
    }


def _record_failed_import_run(
    *,
    payload: Any,
    raw_bytes: Optional[bytes],
    started_at: datetime,
    batch_size: int,
    error_code: str,
    error_message: str,
    actor: str,
) -> Optional[str]:
    """Best-effort standalone FAILED audit row (written outside the rolled-back data transaction)."""
    try:
        safe_payload = payload if isinstance(payload, dict) else {}
        touched_items = safe_payload.get("items") if isinstance(safe_payload.get("items"), list) else []
        hashes = _resolve_import_hashes(safe_payload, raw_bytes)
        finished_at = datetime.now(timezone.utc)
        run_id = _new_import_run_id(hashes["source_sha256"])
        metadata = safe_payload.get("metadata") if isinstance(safe_payload.get("metadata"), dict) else {}
        counts = _new_import_counts()
        counts["total"] = len(touched_items)
        record = {
            "run_id": run_id,
            "status": "FAILED",
            "applied": False,
            "actor": actor,
            **hashes,
            "source_filename": _clean_import_text(metadata.get("source_filename"), 120),
            "started_at": started_at.isoformat(),
            "finished_at": finished_at.isoformat(),
            "duration_ms": round((finished_at - started_at).total_seconds() * 1000.0, 1),
            "batch_size": batch_size,
            "batch_count": 0,
            "batches": [],
            "counts": counts,
            "will_add": 0,
            "error": {"code": error_code, "message": error_message[:500]},
            "watchlist": {},
            "groups": {},
            "warnings": [],
            "items": [],
        }
        ensure_intelligence_tables()
        db = SessionLocal()
        try:
            _upsert_setting_row(db, f"{WATCHLIST_IMPORT_RUN_KEY_PREFIX}{run_id}", record)
            index = _read_import_runs_index(db)
            summary = {
                key: value
                for key, value in record.items()
                if key not in ("items", "watchlist", "groups", "source_metadata")
            }
            index["runs"] = [summary, *[r for r in index["runs"] if r.get("run_id") != run_id]][
                :MAX_WATCHLIST_IMPORT_RUNS
            ]
            index["updated_at"] = finished_at.isoformat()
            _prune_import_run_rows(db, {str(r.get("run_id")) for r in index["runs"]})
            _upsert_setting_row(db, WATCHLIST_IMPORT_RUNS_INDEX_KEY, index)
            db.commit()
        finally:
            db.close()
        return run_id
    except Exception as exc:  # pragma: no cover - failure audit must never mask the original error
        logger.warning("Failed to persist FAILED watchlist import run record: %s", exc)
        return None


def preview_watchlist_import(
    payload: Dict[str, Any],
    *,
    raw_bytes: Optional[bytes] = None,
    batch_size: Any = DEFAULT_WATCHLIST_IMPORT_BATCH_SIZE,
) -> Dict[str, Any]:
    """Dry-run an import source document: per-item status + counts, strictly read-only."""
    payload = _normalize_import_payload(payload)
    _validate_import_source(payload)
    clean_batch_size = _clamp_import_batch_size(batch_size)
    ensure_intelligence_tables()
    db = SessionLocal()
    try:
        current_items, _, _ = _load_watchlist_state(db)
        current_groups, _, _ = _load_groups_state(db)
    finally:
        db.close()
    plan = _build_import_plan(
        payload,
        current_items,
        current_groups,
        batch_size=clean_batch_size,
        raw_bytes=raw_bytes,
    )
    return {
        "status": "PREVIEW",
        "dry_run": True,
        "persisted": False,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_filename": plan["source_filename"],
        "source_sha256": plan["source_sha256"],
        "source_content_sha256": plan["source_content_sha256"],
        "declared_source_sha256": plan["declared_source_sha256"],
        "hash_mode": plan["hash_mode"],
        "source_metadata": plan["source_metadata"],
        "batch_size": plan["batch_size"],
        "batch_count": len(plan["batches"]),
        "batches": plan["batches"],
        "counts": plan["counts"],
        "will_add": plan["will_add"],
        "items": plan["items"],
        "watchlist": plan["watchlist"],
        "groups": plan["groups"],
        "limits": plan["limits"],
        "warnings": plan["warnings"],
        "issues": plan["issues"],
    }


def import_watchlist_from_payload(
    payload: Dict[str, Any],
    *,
    raw_bytes: Optional[bytes] = None,
    batch_size: Any = DEFAULT_WATCHLIST_IMPORT_BATCH_SIZE,
    actor: str = "admin",
) -> Dict[str, Any]:
    """Atomically merge an imported watchlist source into the personal watchlist & groups.

    - Idempotent: identities already present are left untouched, so a second run adds 0 entries.
    - Atomic: watchlist row, groups row and the APPLIED run record commit in one transaction.
    - Never overwrites note / group / name / added_at; only restores the source's ``pinned``
      flags and never clears a pin the user set locally.
    - Never calls ``replace_watchlist`` and never touches holdings, orders or outbound messaging.
    """
    payload = _normalize_import_payload(payload)
    _validate_import_source(payload)
    clean_batch_size = _clamp_import_batch_size(batch_size)
    started_at = datetime.now(timezone.utc)
    with _WATCHLIST_IMPORT_LOCK:
        ensure_intelligence_tables()
        db = SessionLocal()
        try:
            current_items, _, _ = _load_watchlist_state(db)
            current_groups, _, _ = _load_groups_state(db)
            plan = _build_import_plan(
                payload,
                current_items,
                current_groups,
                batch_size=clean_batch_size,
                raw_bytes=raw_bytes,
            )
            finished_at = datetime.now(timezone.utc)
            run_id = _new_import_run_id(plan["source_sha256"])
            data_changed = bool(plan["watchlist_changed"] or plan["groups_changed"])
            status = "APPLIED" if data_changed else "NOOP"
            summary = _import_run_summary(
                run_id=run_id,
                status=status,
                plan=plan,
                started_at=started_at,
                finished_at=finished_at,
                actor=actor,
            )
            run_record = {
                **summary,
                "items": plan["items"],
                "group_plans": plan["groups"].get("group_plans", []),
                "system_groups": plan["groups"].get("system_groups", []),
                "issues": plan["issues"],
            }
            now_iso = finished_at.isoformat()
            if plan["watchlist_changed"]:
                _upsert_setting_row(
                    db, WATCHLIST_ROW_KEY, {"items": plan["merged_items"], "updated_at": now_iso}
                )
            if plan["groups_changed"]:
                _upsert_setting_row(
                    db, WATCHLIST_GROUPS_ROW_KEY, {"groups": plan["merged_groups"], "updated_at": now_iso}
                )
            _upsert_setting_row(db, f"{WATCHLIST_IMPORT_RUN_KEY_PREFIX}{run_id}", run_record)
            index = _read_import_runs_index(db)
            index["runs"] = [
                summary,
                *[r for r in index["runs"] if r.get("run_id") != run_id],
            ][:MAX_WATCHLIST_IMPORT_RUNS]
            index["updated_at"] = now_iso
            _prune_import_run_rows(db, {str(r.get("run_id")) for r in index["runs"]})
            _upsert_setting_row(db, WATCHLIST_IMPORT_RUNS_INDEX_KEY, index)
            db.commit()
        except Exception as exc:
            db.rollback()
            error_code = getattr(exc, "code", None) or "IMPORT_TRANSACTION_FAILED"
            error_message = str(exc) or type(exc).__name__
            _record_failed_import_run(
                payload=payload,
                raw_bytes=raw_bytes,
                started_at=started_at,
                batch_size=clean_batch_size,
                error_code=str(error_code),
                error_message=error_message,
                actor=actor,
            )
            if isinstance(exc, WatchlistImportError):
                raise
            if isinstance(exc, ValueError):
                raise
            raise WatchlistImportError(
                f"导入失败，事务已回滚，自选与分组保持原样：{error_message}",
                code="IMPORT_TRANSACTION_FAILED",
            ) from exc
        finally:
            db.close()

    gateway.cache.invalidate_prefix("workbench_pulse:")
    return {
        **summary,
        "persisted": True,
        "record_key": f"{WATCHLIST_IMPORT_RUN_KEY_PREFIX}{run_id}",
        "runs_index_key": WATCHLIST_IMPORT_RUNS_INDEX_KEY,
        "data_changed": data_changed,
    }


def list_watchlist_import_runs(limit: int = MAX_WATCHLIST_IMPORT_RUNS) -> Dict[str, Any]:
    try:
        clean_limit = max(1, min(int(limit), MAX_WATCHLIST_IMPORT_RUNS))
    except (TypeError, ValueError):
        clean_limit = MAX_WATCHLIST_IMPORT_RUNS
    ensure_intelligence_tables()
    db = SessionLocal()
    try:
        index = _read_import_runs_index(db)
    finally:
        db.close()
    runs = list(index.get("runs") or [])[:clean_limit]
    return {
        "runs": runs,
        "count": len(runs),
        "limit": clean_limit,
        "total_recorded": len(index.get("runs") or []),
        "max_recorded": MAX_WATCHLIST_IMPORT_RUNS,
        "updated_at": index.get("updated_at"),
    }


def get_watchlist_import_run(run_id: str) -> Dict[str, Any]:
    clean = str(run_id or "").strip()
    if not clean or len(clean) > 48 or any(ch not in "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz-_.:" for ch in clean):
        raise KeyError(run_id)
    ensure_intelligence_tables()
    db = SessionLocal()
    try:
        row = _setting_row(db, f"{WATCHLIST_IMPORT_RUN_KEY_PREFIX}{clean}")
        if row is None or not row.value_json:
            raise KeyError(run_id)
        record = json.loads(row.value_json)
    finally:
        db.close()
    return {"run_id": clean, "record": record, "persisted": True}


def get_market_sessions(
    now_utc: Optional[datetime] = None,
    *,
    include_crypto: bool = False,
) -> List[Dict[str, Any]]:
    """Compute real-time trading session state honoring holidays, early closes, DST, and lunch breaks."""
    from services.market_calendar import get_all_live_market_sessions

    markets: Tuple[str, ...] = ("US", "HK", "CN", "CRYPTO") if include_crypto else ("US", "HK", "CN")
    return get_all_live_market_sessions(now_utc=now_utc, markets=markets)


def _split_workbench_sessions(
    now_utc: Optional[datetime] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Compute all 4 market sessions once and reuse the 3-market prefix for `sessions`."""
    all_sessions = get_market_sessions(now_utc=now_utc, include_crypto=True)
    core_sessions = [s for s in all_sessions if s.get("market_code") != "CRYPTO"]
    return core_sessions, all_sessions


def warmup_workbench_quotes() -> Dict[str, Any]:
    """Non-blocking startup warmup for pulse benchmarks and top watchlist quotes."""
    bench_syms: List[str] = [
        spec["symbol"]
        for specs in PULSE_BENCHMARKS.values()
        for spec in specs
    ] + [spec["symbol"] for spec in CRYPTO_PULSE_BENCHMARKS]
    try:
        wl_items = get_watchlist().get("items") or []
    except Exception:
        wl_items = _seed_default_items()
    top_wl = [
        it["canonical_symbol"]
        for it in wl_items
        if isinstance(it, dict) and not it.get("pending") and it.get("canonical_symbol")
    ][:12]
    all_syms = list(dict.fromkeys(bench_syms + top_wl))
    quotes = gateway.get_quotes_batch(
        all_syms,
        force_refresh=False,
        max_workers=min(20, max(1, len(all_syms))),
        per_symbol_timeout=3.0,
    )
    ok_count = sum(1 for q in quotes.values() if _usable_price(q) is not None)
    return {"requested": len(all_syms), "warmed": ok_count}


def _usable_price(q: Dict[str, Any]) -> Optional[float]:
    if not isinstance(q, dict):
        return None
    if q.get("quality_status") == QualityStatus.UNAVAILABLE:
        return None
    raw = q.get("price")
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None
    val = float(raw)
    return val if math.isfinite(val) and val > 0 else None


def _usable_change(q: Dict[str, Any]) -> Optional[float]:
    if _usable_price(q) is None:
        return None
    raw = q.get("change_percent")
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None
    val = float(raw)
    return round(val, 2) if math.isfinite(val) else None


def _load_holding_map(db: Any = None) -> Dict[str, Dict[str, Any]]:
    owns_session = db is None
    session = SessionLocal() if owns_session else db
    try:
        rows = session.query(PortfolioHolding).filter(PortfolioHolding.quantity > 0).all()
        out: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            try:
                canon = resolve_symbol_identity(r.symbol)["canonical"]
            except InvalidSymbolError:
                canon = str(r.symbol).upper()
            out[canon] = {
                "symbol": canon,
                "quantity": float(r.quantity),
                "avg_cost": float(r.avg_cost or 0.0),
            }
        return out
    except Exception:
        return {}
    finally:
        if owns_session:
            session.close()


def _load_earnings_radar(
    target_symbols: List[str],
    holdings: Dict[str, Dict[str, Any]],
    *,
    db: Any = None,
) -> Dict[str, Any]:
    """Read real `next_earnings_days` from persisted fundamentals snapshots (never fabricated)."""
    ensure_market_tables()
    upcoming: List[Dict[str, Any]] = []
    undisclosed: List[str] = []
    owns_session = db is None
    session = SessionLocal() if owns_session else db
    try:
        rows = (
            session.query(
                FundamentalSnapshotRecord.symbol,
                FundamentalSnapshotRecord.name,
                FundamentalSnapshotRecord.market,
                FundamentalSnapshotRecord.next_earnings_days,
                FundamentalSnapshotRecord.fetched_at,
            )
            .filter(FundamentalSnapshotRecord.symbol.in_(target_symbols))
            .all()
            if target_symbols
            else []
        )
        by_sym = {r[0]: r for r in rows}
        for sym in target_symbols:
            rec = by_sym.get(sym)
            days = rec[3] if rec is not None else None
            if isinstance(days, int) and 0 <= days <= 180:
                fetched_at = rec[4]
                upcoming.append(
                    {
                        "symbol": sym,
                        "name": (rec[1] if rec else None) or sym,
                        "market": (rec[2] if rec else None) or "us_equity",
                        "next_earnings_days": days,
                        "in_portfolio": sym in holdings,
                        "urgency": "HIGH" if days <= 7 else ("MEDIUM" if days <= 21 else "NORMAL"),
                        "as_of": fetched_at.replace(tzinfo=timezone.utc).isoformat()
                        if fetched_at
                        else None,
                    }
                )
            else:
                undisclosed.append(sym)
    except Exception as exc:
        logger.warning("Failed to load earnings radar: %s", exc)
    finally:
        if owns_session:
            session.close()

    upcoming.sort(key=lambda x: x["next_earnings_days"])
    return {
        "upcoming": upcoming,
        "undisclosed_symbols": undisclosed,
        "undisclosed_count": len(undisclosed),
    }


def _load_pulse_pg_single_roundtrip(
    *,
    win_limit: int,
    hard_cap: int,
    skip_earnings_db: bool,
) -> Optional[Tuple[Dict[str, Any], Dict[str, Dict[str, Any]], Dict[str, Any]]]:
    """Fetch projected watchlist window + holdings + earnings radar in ONE single PostgreSQL SQL roundtrip.

    Uses AUTOCOMMIT on a single pooled connection (zero BEGIN/ROLLBACK RTTs, zero writes).
    """
    if getattr(database.engine.dialect, "name", "") != "postgresql":
        return None
    try:
        earns_cte = (
            "earns AS (SELECT '[]'::jsonb AS earnings_json)"
            if skip_earnings_db
            else """
            radar_syms AS (
                SELECT DISTINCT sym FROM (
                    SELECT COALESCE(item->>'canonical_symbol', item->>'symbol') AS sym
                    FROM selected
                    WHERE NOT COALESCE((item->>'pending')::boolean, false)
                    UNION
                    SELECT symbol AS sym FROM portfolio_holdings WHERE quantity > 0
                ) s WHERE sym IS NOT NULL
            ),
            earns AS (
                SELECT COALESCE(
                    jsonb_agg(
                        jsonb_build_object(
                            'symbol', f.symbol,
                            'name', f.name,
                            'market', f.market,
                            'next_earnings_days', f.next_earnings_days,
                            'fetched_at', f.fetched_at
                        )
                    ),
                    '[]'::jsonb
                ) AS earnings_json
                FROM fundamentals_snapshots f
                WHERE f.symbol IN (SELECT sym FROM radar_syms)
            )
            """
        )
        sql_str = f"""
            WITH wl AS (
                SELECT value_json::jsonb AS doc
                FROM app_settings
                WHERE key = :wl_key
                LIMIT 1
            ),
            elems AS (
                SELECT elem, ord
                FROM wl, jsonb_array_elements(COALESCE(wl.doc->'items', '[]'::jsonb)) WITH ORDINALITY AS t(elem, ord)
            ),
            selected AS (
                SELECT
                    ord,
                    jsonb_build_object(
                        'symbol', COALESCE(elem->>'canonical_symbol', elem->>'symbol'),
                        'canonical_symbol', COALESCE(elem->>'canonical_symbol', elem->>'symbol'),
                        'name', COALESCE(elem->>'name', ''),
                        'market', elem->>'market',
                        'currency', elem->>'currency',
                        'market_timezone', elem->>'market_timezone',
                        'group', COALESCE(elem->>'group', ''),
                        'note', COALESCE(elem->>'note', ''),
                        'pinned', COALESCE((elem->>'pinned')::boolean, false),
                        'pending', COALESCE((elem->>'pending')::boolean, false),
                        'added_at', COALESCE(elem->>'added_at', ''),
                        'raw_code', elem->>'raw_code',
                        'resolution_status', elem->>'resolution_status',
                        'resolution_reason', elem->>'resolution_reason'
                    ) AS item
                FROM elems
                WHERE ord <= :win_end OR COALESCE((elem->>'pinned')::boolean, false)
                ORDER BY ord
                LIMIT :hard_cap
            ),
            holds AS (
                SELECT COALESCE(
                    jsonb_agg(
                        jsonb_build_object(
                            'symbol', symbol,
                            'quantity', quantity,
                            'avg_cost', COALESCE(avg_cost, 0)
                        )
                    ),
                    '[]'::jsonb
                ) AS holdings_json
                FROM portfolio_holdings
                WHERE quantity > 0
            ),
            {earns_cte}
            SELECT
                EXISTS(SELECT 1 FROM wl) AS row_exists,
                (SELECT count(*) FROM elems) AS total_count,
                (SELECT count(*) FROM elems WHERE COALESCE((elem->>'pending')::boolean, false)) AS pending_count,
                (SELECT doc->>'updated_at' FROM wl) AS updated_at,
                COALESCE((SELECT jsonb_agg(item ORDER BY ord) FROM selected), '[]'::jsonb)::text AS items_json,
                (SELECT holdings_json::text FROM holds) AS holdings_json,
                (SELECT earnings_json::text FROM earns) AS earnings_json
            """
        row = database.execute_pg_readonly_fetchone(
            sql_str,
            {"wl_key": WATCHLIST_ROW_KEY, "win_end": win_limit, "hard_cap": hard_cap},
        )
        if row is None:
            return None
        row_exists = bool(row[0])
        if not row_exists:
            seeded = _seed_default_items()
            wl_data: Dict[str, Any] = {
                "items": seeded,
                "count": len(seeded),
                "total_count": len(seeded),
                "loaded_count": len(seeded),
                "next_offset": len(seeded),
                "has_more": False,
                "pending_count": 0,
                "persisted": False,
                "updated_at": None,
            }
        else:
            total_count = int(row[1] or 0)
            pending_count = int(row[2] or 0)
            updated_at = row[3]
            raw_items = json.loads(row[4] or "[]")
            items = _normalize_raw_watchlist_entries(raw_items if isinstance(raw_items, list) else [])
            next_off = min(total_count, win_limit)
            wl_data = {
                "items": items,
                "count": total_count,
                "total_count": total_count,
                "loaded_count": len(items),
                "next_offset": next_off,
                "has_more": next_off < total_count,
                "pending_count": pending_count,
                "persisted": True,
                "updated_at": updated_at,
            }

        holdings: Dict[str, Dict[str, Any]] = {}
        for h in json.loads(row[5] or "[]"):
            try:
                canon = resolve_symbol_identity(h.get("symbol"))["canonical"]
            except InvalidSymbolError:
                canon = str(h.get("symbol") or "").upper()
            if canon:
                holdings[canon] = {
                    "symbol": canon,
                    "quantity": float(h.get("quantity") or 0.0),
                    "avg_cost": float(h.get("avg_cost") or 0.0),
                }

        active_syms = [it["canonical_symbol"] for it in wl_data["items"] if not it.get("pending")]
        radar_symbols = list(dict.fromkeys(list(holdings.keys()) + active_syms[:120]))
        if skip_earnings_db:
            earnings_radar = {
                "upcoming": [],
                "undisclosed_symbols": radar_symbols,
                "undisclosed_count": len(radar_symbols),
            }
        else:
            by_sym = {
                str(e.get("symbol") or ""): e
                for e in json.loads(row[6] or "[]")
                if isinstance(e, dict) and e.get("symbol")
            }
            upcoming: List[Dict[str, Any]] = []
            undisclosed: List[str] = []
            for sym in radar_symbols:
                rec = by_sym.get(sym)
                days = rec.get("next_earnings_days") if rec is not None else None
                if isinstance(days, int) and 0 <= days <= 180:
                    fetched_raw = rec.get("fetched_at")
                    as_of_iso: Optional[str] = None
                    if isinstance(fetched_raw, str) and fetched_raw:
                        as_of_iso = fetched_raw if ("+" in fetched_raw or fetched_raw.endswith("Z")) else f"{fetched_raw}+00:00"
                    upcoming.append(
                        {
                            "symbol": sym,
                            "name": rec.get("name") or sym,
                            "market": rec.get("market") or "us_equity",
                            "next_earnings_days": days,
                            "in_portfolio": sym in holdings,
                            "urgency": "HIGH" if days <= 7 else ("MEDIUM" if days <= 21 else "NORMAL"),
                            "as_of": as_of_iso,
                        }
                    )
                else:
                    undisclosed.append(sym)
            upcoming.sort(key=lambda x: x["next_earnings_days"])
            earnings_radar = {
                "upcoming": upcoming,
                "undisclosed_symbols": undisclosed,
                "undisclosed_count": len(undisclosed),
            }
        return wl_data, holdings, earnings_radar
    except Exception as exc:
        logger.debug("PostgreSQL single-roundtrip pulse bundle fallback: %s", exc)
        return None


def _load_pulse_db_bundle(
    *,
    public_only: bool,
    watchlist_limit: Optional[int],
    skip_earnings_db: bool,
) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]], Dict[str, Any]]:
    """Load watchlist window, holdings, and earnings radar over ONE single DB session."""
    if public_only:
        wl_items = _seed_default_items()
        wl_data: Dict[str, Any] = {
            "items": wl_items,
            "count": len(wl_items),
            "total_count": len(wl_items),
            "loaded_count": len(wl_items),
            "next_offset": len(wl_items),
            "has_more": False,
            "pending_count": 0,
            "persisted": False,
            "updated_at": None,
        }
        holdings: Dict[str, Dict[str, Any]] = {}
        radar_symbols = [it["canonical_symbol"] for it in wl_items if not it.get("pending")][:120]
        if skip_earnings_db:
            earnings_radar = {
                "upcoming": [],
                "undisclosed_symbols": radar_symbols,
                "undisclosed_count": len(radar_symbols),
            }
        else:
            earnings_radar = _load_earnings_radar(radar_symbols, holdings)
        return wl_data, holdings, earnings_radar

    # Check warm full watchlist cache first
    cached_wl: Optional[Dict[str, Any]] = None
    key = _watchlist_cache_key()
    now_mono = time.monotonic()
    with _watchlist_cache_lock:
        hit = _watchlist_cache.get(key)
        if hit is not None and hit[0] > now_mono:
            cached_wl = copy.deepcopy(hit[1])

    ensure_intelligence_tables()
    ensure_market_tables()

    if cached_wl is None and getattr(database.engine.dialect, "name", "") == "postgresql":
        eff_limit = watchlist_limit if watchlist_limit is not None else PULSE_WATCHLIST_WINDOW_LIMIT
        single_res = _load_pulse_pg_single_roundtrip(
            win_limit=eff_limit,
            hard_cap=max(eff_limit, PULSE_WATCHLIST_HARD_CAP),
            skip_earnings_db=skip_earnings_db,
        )
        if single_res is not None:
            return single_res
    db = SessionLocal()
    try:
        if cached_wl is not None:
            all_items = list(cached_wl.get("items") or [])
            total_count = len(all_items)
            if watchlist_limit is not None and total_count > watchlist_limit:
                sel = all_items[:watchlist_limit]
                sel_syms = {it["canonical_symbol"] for it in sel}
                for it in all_items[watchlist_limit:]:
                    if it.get("pinned") and it["canonical_symbol"] not in sel_syms and len(sel) < PULSE_WATCHLIST_HARD_CAP:
                        sel.append(it)
                        sel_syms.add(it["canonical_symbol"])
                wl_data = {
                    "items": sel,
                    "count": total_count,
                    "total_count": total_count,
                    "loaded_count": len(sel),
                    "next_offset": min(total_count, watchlist_limit),
                    "has_more": watchlist_limit < total_count,
                    "pending_count": sum(1 for it in all_items if it.get("pending")),
                    "persisted": bool(cached_wl.get("persisted")),
                    "updated_at": cached_wl.get("updated_at"),
                }
            else:
                wl_data = {
                    "items": all_items,
                    "count": total_count,
                    "total_count": total_count,
                    "loaded_count": total_count,
                    "next_offset": total_count,
                    "has_more": False,
                    "pending_count": sum(1 for it in all_items if it.get("pending")),
                    "persisted": bool(cached_wl.get("persisted")),
                    "updated_at": cached_wl.get("updated_at"),
                }
        else:
            is_pg = getattr(database.engine.dialect, "name", "") == "postgresql"
            eff_limit = watchlist_limit if watchlist_limit is not None else (PULSE_WATCHLIST_WINDOW_LIMIT if is_pg else None)
            proj = (
                _load_watchlist_pg_projected_slice(
                    db,
                    offset=0,
                    limit=eff_limit,
                    include_pinned=True,
                    hard_cap=max(eff_limit, PULSE_WATCHLIST_HARD_CAP),
                )
                if (is_pg and eff_limit is not None)
                else None
            )
            if proj is not None:
                wl_data = proj
            else:
                items, persisted, updated_at = _load_watchlist_state(db)
                total_count = len(items)
                full_res = {
                    "items": items,
                    "count": total_count,
                    "persisted": persisted,
                    "updated_at": updated_at,
                }
                with _watchlist_cache_lock:
                    _watchlist_cache[key] = (
                        time.monotonic() + _WATCHLIST_CACHE_TTL_SECONDS,
                        copy.deepcopy(full_res),
                    )
                if eff_limit is not None and total_count > eff_limit:
                    sel = items[:eff_limit]
                    sel_syms = {it["canonical_symbol"] for it in sel}
                    for it in items[eff_limit:]:
                        if it.get("pinned") and it["canonical_symbol"] not in sel_syms and len(sel) < PULSE_WATCHLIST_HARD_CAP:
                            sel.append(it)
                            sel_syms.add(it["canonical_symbol"])
                    wl_data = {
                        "items": sel,
                        "count": total_count,
                        "total_count": total_count,
                        "loaded_count": len(sel),
                        "next_offset": min(total_count, eff_limit),
                        "has_more": eff_limit < total_count,
                        "pending_count": sum(1 for it in items if it.get("pending")),
                        "persisted": persisted,
                        "updated_at": updated_at,
                    }
                else:
                    wl_data = {
                        "items": items,
                        "count": total_count,
                        "total_count": total_count,
                        "loaded_count": total_count,
                        "next_offset": total_count,
                        "has_more": False,
                        "pending_count": sum(1 for it in items if it.get("pending")),
                        "persisted": persisted,
                        "updated_at": updated_at,
                    }

        holdings = _load_holding_map(db=db)
        active_syms = [it["canonical_symbol"] for it in wl_data["items"] if not it.get("pending")]
        radar_symbols = list(dict.fromkeys(list(holdings.keys()) + active_syms[:120]))
        if skip_earnings_db:
            earnings_radar = {
                "upcoming": [],
                "undisclosed_symbols": radar_symbols,
                "undisclosed_count": len(radar_symbols),
            }
        else:
            earnings_radar = _load_earnings_radar(radar_symbols, holdings, db=db)
        return wl_data, holdings, earnings_radar
    finally:
        db.close()


def get_workbench_pulse(
    refresh: bool = False,
    *,
    public_only: bool = False,
    watchlist_limit: Optional[int] = None,
    skip_earnings_db: bool = False,
) -> Dict[str, Any]:
    """Aggregate cross-market benchmarks, sessions, watchlist quotes, movers, and earnings radar."""
    scope = "public" if public_only else "owner"
    eng_id = id(database.engine)
    fast_cache_key = f"workbench_pulse:{scope}:{eng_id}:{watchlist_limit or 'auto'}:{int(skip_earnings_db)}"
    t_req_start = time.perf_counter()

    if not refresh:
        cached = gateway.cache.get(fast_cache_key)
        if isinstance(cached, dict):
            out = dict(cached)
            core_sessions, all_sessions = _split_workbench_sessions()
            out["sessions"] = core_sessions
            out["all_sessions"] = all_sessions
            out["cache_hit"] = True
            return out

    # 1. Start static benchmark + crypto quotes IMMEDIATELY (zero DB dependency),
    #    overlapping completely with the single-session DB bundle read.
    benchmark_syms: List[str] = [
        spec["symbol"]
        for specs in PULSE_BENCHMARKS.values()
        for spec in specs
    ]
    crypto_syms: List[str] = [spec["symbol"] for spec in CRYPTO_PULSE_BENCHMARKS]
    static_syms = list(dict.fromkeys(benchmark_syms + crypto_syms))

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_static_quotes = pool.submit(
            gateway.get_quotes_batch,
            static_syms,
            force_refresh=refresh,
            max_workers=min(12, max(1, len(static_syms))),
            per_symbol_timeout=2.0,
        )
        wl_data, holdings, earnings_radar = _load_pulse_db_bundle(
            public_only=public_only,
            watchlist_limit=watchlist_limit,
            skip_earnings_db=skip_earnings_db,
        )

        wl_items = wl_data["items"]
        active_items = [it for it in wl_items if not it.get("pending")]
        pending_items = [it for it in wl_items if it.get("pending")]

        # Priority order: active holdings -> pinned items -> top watchlist items (capped at MAX_PULSE_LIVE_QUOTES)
        priority_live_syms: List[str] = []
        priority_seen = set()
        for it in active_items:
            sym = it["canonical_symbol"]
            if sym in holdings and sym not in priority_seen:
                priority_seen.add(sym)
                priority_live_syms.append(sym)
        for it in active_items:
            sym = it["canonical_symbol"]
            if it.get("pinned") and sym not in priority_seen and len(priority_live_syms) < MAX_PULSE_LIVE_QUOTES:
                priority_seen.add(sym)
                priority_live_syms.append(sym)
        for it in active_items:
            sym = it["canonical_symbol"]
            if sym not in priority_seen and len(priority_live_syms) < MAX_PULSE_LIVE_QUOTES:
                priority_seen.add(sym)
                priority_live_syms.append(sym)

        static_set = set(static_syms)
        extra_wl_syms = [s for s in priority_live_syms if s not in static_set]
        elapsed_so_far = time.perf_counter() - t_req_start
        # Preserve snappy cold first-paint under high-RTT WAN (<=5s budget): if DB connect
        # already consumed most of the budget, bound synchronous wait while background workers
        # continue warming gateway.cache for instant subsequent SSE/deferred hydration.
        extra_timeout = 1.6 if refresh else min(1.6, max(0.25, 4.30 - elapsed_so_far))
        f_extra_quotes = (
            pool.submit(
                gateway.get_quotes_batch,
                extra_wl_syms,
                force_refresh=refresh,
                max_workers=min(16, max(1, len(extra_wl_syms))),
                per_symbol_timeout=extra_timeout,
            )
            if extra_wl_syms
            else None
        )
        batch_quotes: Dict[str, Dict[str, Any]] = dict(f_static_quotes.result())
        if f_extra_quotes is not None:
            batch_quotes.update(f_extra_quotes.result())

    markets_pulse: Dict[str, List[Dict[str, Any]]] = {}
    vix_quote: Dict[str, Any] = {}
    for region, specs in PULSE_BENCHMARKS.items():
        region_cards: List[Dict[str, Any]] = []
        for spec in specs:
            sym = spec["symbol"]
            q = batch_quotes.get(sym) or {
                "symbol": sym,
                "canonical_symbol": sym,
                "price": None,
                "change_percent": None,
                "currency": spec["unit"] if spec["unit"] in ("USD", "HKD", "CNY") else "USD",
                "quality_status": QualityStatus.UNAVAILABLE,
                "source": "none",
                "updated_at": None,
            }
            if sym == "^VIX":
                vix_quote = q
            price = _usable_price(q)
            chg = _usable_change(q)
            region_cards.append(
                {
                    "symbol": sym,
                    "label": spec["label"],
                    "name": spec["name"],
                    "unit": spec["unit"],
                    "currency": q.get("currency") or (spec["unit"] if spec["unit"] in ("USD", "HKD", "CNY") else "USD"),
                    "price": price,
                    "change": q.get("change") if price is not None else None,
                    "change_percent": chg,
                    "quality_status": q.get("quality_status") or QualityStatus.UNAVAILABLE,
                    "source": q.get("source") or "none",
                    "updated_at": q.get("updated_at"),
                }
            )
        markets_pulse[region] = region_cards

    # Phase 1 VIX honesty preserved verbatim (<14 COMPLACENT, >25 HIGH_VOLATILITY, else NORMAL; None when unavailable)
    vix_price = _usable_price(vix_quote)
    vix_available = vix_price is not None
    if vix_available:
        if vix_price > 25.0:
            market_regime: Optional[str] = "HIGH_VOLATILITY"
        elif vix_price < 14.0:
            market_regime = "COMPLACENT"
        else:
            market_regime = "NORMAL"
    else:
        market_regime = None

    # 2. Personal watchlist live quotes (reusing concurrent batch results + instant cached/deferred catalog passthrough)
    live_quotes_map: Dict[str, Dict[str, Any]] = {
        sym: batch_quotes[sym]
        for sym in priority_live_syms
        if sym in batch_quotes
    }

    watchlist_quotes: List[Dict[str, Any]] = []
    movers: List[Dict[str, Any]] = []
    for item in wl_items:
        sym = item["canonical_symbol"]
        if item.get("pending"):
            watchlist_quotes.append(
                {
                    **item,
                    "price": None,
                    "change": None,
                    "change_percent": None,
                    "volume": None,
                    "pe_ratio": None,
                    "market_cap": None,
                    "quality_status": QualityStatus.UNAVAILABLE,
                    "quote_deferred": True,
                    "source": "pending_resolution",
                    "updated_at": None,
                    "in_portfolio": False,
                    "holding_quantity": 0.0,
                }
            )
            continue
        q = live_quotes_map.get(sym)
        quote_deferred = False
        if q is None:
            cached_q = gateway.cache.get(f"quote:{sym}")
            if isinstance(cached_q, dict):
                q = cached_q
            else:
                quote_deferred = True
                q = {
                    "symbol": sym,
                    "canonical_symbol": sym,
                    "name": item.get("name") or _DEFAULT_NAME_BY_SYMBOL.get(sym, sym),
                    "price": None,
                    "change_percent": None,
                    "currency": item["currency"],
                    "market": item["market"],
                    "quality_status": "DEFERRED",
                    "source": "watchlist_catalog",
                    "updated_at": None,
                }
        price = _usable_price(q)
        chg = _usable_change(q)
        holding = holdings.get(sym)
        row = {
            **item,
            "name": q.get("name") or item.get("name") or _DEFAULT_NAME_BY_SYMBOL.get(sym, sym),
            "price": price,
            "change": q.get("change") if price is not None else None,
            "change_percent": chg,
            "volume": q.get("volume") if price is not None else None,
            "pe_ratio": q.get("pe_ratio") if price is not None else None,
            "market_cap": q.get("market_cap") if price is not None else None,
            "quality_status": q.get("quality_status") or QualityStatus.UNAVAILABLE,
            "quote_deferred": quote_deferred,
            "source": q.get("source") or "none",
            "updated_at": q.get("updated_at"),
            "in_portfolio": holding is not None,
            "holding_quantity": holding["quantity"] if holding else 0.0,
        }
        watchlist_quotes.append(row)

        if price is not None and chg is not None and abs(chg) >= 3.0:
            movers.append(
                {
                    "symbol": sym,
                    "name": row["name"],
                    "market": row["market"],
                    "currency": row["currency"],
                    "price": price,
                    "change_percent": chg,
                    "direction": "UP" if chg > 0 else "DOWN",
                    "reason": f"日内显著{'上涨' if chg > 0 else '下跌'} {chg:+.2f}%",
                    "in_portfolio": row["in_portfolio"],
                    "quality_status": row["quality_status"],
                }
            )

    movers.sort(key=lambda m: abs(m["change_percent"]), reverse=True)

    crypto_cards: List[Dict[str, Any]] = []
    for spec in CRYPTO_PULSE_BENCHMARKS:
        sym = spec["symbol"]
        q = batch_quotes.get(sym) or {
            "symbol": sym,
            "canonical_symbol": sym,
            "price": None,
            "change_percent": None,
            "currency": "USD",
            "quality_status": QualityStatus.UNAVAILABLE,
            "source": "none",
            "updated_at": None,
        }
        price = _usable_price(q)
        chg = _usable_change(q)
        crypto_cards.append(
            {
                "symbol": sym,
                "label": spec["label"],
                "name": spec["name"],
                "unit": spec["unit"],
                "currency": q.get("currency") or "USD",
                "price": price,
                "change": q.get("change") if price is not None else None,
                "change_percent": chg,
                "quality_status": q.get("quality_status") or QualityStatus.UNAVAILABLE,
                "source": q.get("source") or "none",
                "updated_at": q.get("updated_at"),
            }
        )

    total_wl_count = int(wl_data.get("total_count", wl_data.get("count", len(watchlist_quotes))))
    total_pending_count = int(wl_data.get("pending_count", len(pending_items)))
    next_wl_offset = int(wl_data.get("next_offset", len(watchlist_quotes)))
    has_more_wl = bool(wl_data.get("has_more", next_wl_offset < total_wl_count))
    core_sessions, all_sessions = _split_workbench_sessions()
    payload = {
        "as_of": datetime.now(timezone.utc).isoformat(),
        "cache_hit": False,
        "sessions": core_sessions,
        "all_sessions": all_sessions,
        "vix_available": vix_available,
        "vix_level": vix_price,
        "market_regime": market_regime,
        "markets": markets_pulse,
        "crypto_pulse": crypto_cards,
        "watchlist": {
            "items": watchlist_quotes,
            "count": total_wl_count,
            "total_count": total_wl_count,
            "loaded_count": len(watchlist_quotes),
            "next_offset": next_wl_offset,
            "has_more": has_more_wl,
            "pending_count": total_pending_count,
            "persisted": wl_data["persisted"],
            "updated_at": wl_data["updated_at"],
        },
        "movers": movers[:8],
        "earnings_radar": earnings_radar,
    }
    gateway.cache.set(fast_cache_key, payload, ttl_seconds=60)
    return payload
