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

import hashlib
import json
import logging
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time as dt_time, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from data_gateway.gateway import gateway
from data_gateway.quality import QualityStatus
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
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
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to load default_watchlist_catalog.json, using fallback: %s", exc)
    return list(_FALLBACK_STARTER_WATCHLIST), list(_FALLBACK_STARTER_GROUPS)


DEFAULT_STARTER_WATCHLIST, DEFAULT_STARTER_GROUPS = _load_default_watchlist_catalog()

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


def _normalize_watchlist_entry(raw: Dict[str, Any], now_iso: Optional[str] = None) -> Dict[str, Any]:
    sym_raw = str(raw.get("symbol") or raw.get("canonical_symbol") or "").strip()
    ident = resolve_symbol_identity(sym_raw)
    canon = ident["canonical"]
    group = str(raw.get("group") or "").strip() or _default_group_for_market(ident["market"])
    name = str(raw.get("name") or "").strip()[:80] or _DEFAULT_NAME_BY_SYMBOL.get(canon, "")
    note = str(raw.get("note") or "").strip()[:120]
    pinned = bool(raw.get("pinned", False))
    added_at = str(raw.get("added_at") or "").strip() or (now_iso or datetime.now(timezone.utc).isoformat())
    return {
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


def get_watchlist() -> Dict[str, Any]:
    """Load persisted personal multi-market watchlist (seeding defaults on first read)."""
    ensure_intelligence_tables()
    db = SessionLocal()
    try:
        row = db.query(AppSetting).filter_by(key=WATCHLIST_ROW_KEY).first()
        if row and row.value_json:
            parsed = json.loads(row.value_json)
            if isinstance(parsed, dict) and isinstance(parsed.get("items"), list):
                items: List[Dict[str, Any]] = []
                seen = set()
                for raw in parsed["items"]:
                    if not isinstance(raw, dict):
                        continue
                    try:
                        entry = _normalize_watchlist_entry(raw)
                    except InvalidSymbolError:
                        continue
                    if entry["canonical_symbol"] not in seen:
                        seen.add(entry["canonical_symbol"])
                        items.append(entry)
                return {
                    "items": items,
                    "count": len(items),
                    "persisted": True,
                    "updated_at": parsed.get("updated_at"),
                }
        items = _seed_default_items()
        return {
            "items": items,
            "count": len(items),
            "persisted": False,
            "updated_at": None,
        }
    except Exception as exc:  # noqa: BLE001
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
    """Remove a symbol (accepts raw or canonical form) from the personal watchlist."""
    ident = resolve_symbol_identity(symbol)
    canonical = ident["canonical"]
    current = get_watchlist()["items"]
    remaining = [it for it in current if it["canonical_symbol"] != canonical]
    removed = len(remaining) != len(current)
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
    clean_syms: List[str] = []
    seen = set()
    for s in (raw.get("symbols") or []):
        try:
            canon = resolve_symbol_identity(str(s))["canonical"]
            if canon not in seen:
                seen.add(canon)
                clean_syms.append(canon)
        except InvalidSymbolError:
            continue
    capped = clean_syms[:MAX_GROUP_SYMBOLS]
    return {
        "id": gid,
        "name": name,
        "description": desc,
        "symbols": capped,
        "count": len(capped),
        "updated_at": str(raw.get("updated_at") or now_iso or datetime.now(timezone.utc).isoformat()),
    }


def _load_custom_groups_raw() -> Tuple[List[Dict[str, Any]], bool, Optional[str]]:
    ensure_intelligence_tables()
    db = SessionLocal()
    try:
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
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to load personal_watchlist_groups: %s", exc)
    finally:
        db.close()

    now_iso = datetime.now(timezone.utc).isoformat()
    seeded = [g for g in (_normalize_group_record(raw, now_iso=now_iso) for raw in DEFAULT_STARTER_GROUPS) if g]
    return seeded, False, None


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
    except Exception:  # noqa: BLE001
        pass

    return saved, target, already


def remove_symbol_from_group(group_id: str, symbol: str) -> Tuple[Dict[str, Any], Dict[str, Any], bool]:
    gid = str(group_id or "").strip()
    canonical = resolve_symbol_identity(symbol)["canonical"]
    groups, _, _ = _load_custom_groups_raw()
    target: Optional[Dict[str, Any]] = None
    for g in groups:
        if g["id"] == gid:
            target = g
            break
    if target is None:
        raise KeyError(f"未找到分组 {gid!r}")

    before = len(target["symbols"])
    target["symbols"] = [s for s in target["symbols"] if s != canonical]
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


def get_market_sessions(
    now_utc: Optional[datetime] = None,
    *,
    include_crypto: bool = False,
) -> List[Dict[str, Any]]:
    """Compute real-time trading session state honoring holidays, early closes, DST, and lunch breaks."""
    from services.market_calendar import get_live_market_session

    markets = ("US", "HK", "CN", "CRYPTO") if include_crypto else ("US", "HK", "CN")
    return [get_live_market_session(m, now_utc=now_utc) for m in markets]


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


def _load_holding_map() -> Dict[str, Dict[str, Any]]:
    db = SessionLocal()
    try:
        rows = db.query(PortfolioHolding).filter(PortfolioHolding.quantity > 0).all()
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
        db.close()


def _load_earnings_radar(target_symbols: List[str], holdings: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Read real `next_earnings_days` from persisted fundamentals snapshots (never fabricated)."""
    ensure_market_tables()
    upcoming: List[Dict[str, Any]] = []
    undisclosed: List[str] = []
    db = SessionLocal()
    try:
        rows = (
            db.query(FundamentalSnapshotRecord)
            .filter(FundamentalSnapshotRecord.symbol.in_(target_symbols))
            .all()
            if target_symbols
            else []
        )
        by_sym = {r.symbol: r for r in rows}
        for sym in target_symbols:
            rec = by_sym.get(sym)
            days = rec.next_earnings_days if rec is not None else None
            if isinstance(days, int) and 0 <= days <= 180:
                upcoming.append(
                    {
                        "symbol": sym,
                        "name": (rec.name if rec else None) or sym,
                        "market": (rec.market if rec else None) or "us_equity",
                        "next_earnings_days": days,
                        "in_portfolio": sym in holdings,
                        "urgency": "HIGH" if days <= 7 else ("MEDIUM" if days <= 21 else "NORMAL"),
                        "as_of": rec.fetched_at.replace(tzinfo=timezone.utc).isoformat()
                        if rec and rec.fetched_at
                        else None,
                    }
                )
            else:
                undisclosed.append(sym)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to load earnings radar: %s", exc)
    finally:
        db.close()

    upcoming.sort(key=lambda x: x["next_earnings_days"])
    return {
        "upcoming": upcoming,
        "undisclosed_symbols": undisclosed,
        "undisclosed_count": len(undisclosed),
    }


def get_workbench_pulse(refresh: bool = False, *, public_only: bool = False) -> Dict[str, Any]:
    """Aggregate cross-market benchmarks, sessions, watchlist quotes, movers, and earnings radar."""
    wl_data = (
        {"items": _seed_default_items(), "persisted": False, "updated_at": None}
        if public_only else get_watchlist()
    )
    wl_items = wl_data["items"]
    wl_symbols = [it["canonical_symbol"] for it in wl_items]
    scope = "public" if public_only else "owner"
    wl_digest = hashlib.sha1(",".join(wl_symbols).encode("utf-8")).hexdigest()[:16]
    cache_key = f"workbench_pulse:{scope}:{len(wl_symbols)}:{wl_digest}"

    if not refresh:
        cached = gateway.cache.get(cache_key)
        if isinstance(cached, dict):
            out = dict(cached)
            out["sessions"] = get_market_sessions()
            out["all_sessions"] = get_market_sessions(include_crypto=True)
            out["cache_hit"] = True
            return out

    holdings = {} if public_only else _load_holding_map()

    # 1. Cross-market global pulse quotes (US / HK / CN / Macro)
    markets_pulse: Dict[str, List[Dict[str, Any]]] = {}
    vix_quote: Dict[str, Any] = {}
    for region, specs in PULSE_BENCHMARKS.items():
        region_cards: List[Dict[str, Any]] = []
        for spec in specs:
            sym = spec["symbol"]
            try:
                q = gateway.get_quote(sym, force_refresh=refresh)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Pulse quote fetch failed for %s: %s", sym, exc)
                q = {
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

    # 2. Personal watchlist live quotes (parallel priority batch + instant cached/deferred catalog passthrough)
    # Priority order: active holdings -> pinned items -> top watchlist items (capped at MAX_PULSE_LIVE_QUOTES)
    priority_live_syms: List[str] = []
    priority_seen = set()
    for it in wl_items:
        sym = it["canonical_symbol"]
        if sym in holdings and sym not in priority_seen:
            priority_seen.add(sym)
            priority_live_syms.append(sym)
    for it in wl_items:
        sym = it["canonical_symbol"]
        if it.get("pinned") and sym not in priority_seen and len(priority_live_syms) < MAX_PULSE_LIVE_QUOTES:
            priority_seen.add(sym)
            priority_live_syms.append(sym)
    for it in wl_items:
        sym = it["canonical_symbol"]
        if sym not in priority_seen and len(priority_live_syms) < MAX_PULSE_LIVE_QUOTES:
            priority_seen.add(sym)
            priority_live_syms.append(sym)

    live_quotes_map: Dict[str, Dict[str, Any]] = {}

    def _fetch_one_quote(sym: str) -> Tuple[str, Dict[str, Any]]:
        try:
            return sym, gateway.get_quote(sym, force_refresh=refresh)
        except Exception:  # noqa: BLE001
            return sym, {
                "symbol": sym,
                "canonical_symbol": sym,
                "name": _DEFAULT_NAME_BY_SYMBOL.get(sym, sym),
                "price": None,
                "change_percent": None,
                "quality_status": QualityStatus.UNAVAILABLE,
                "source": "none",
                "updated_at": None,
            }

    if len(priority_live_syms) > 1:
        with ThreadPoolExecutor(max_workers=min(8, len(priority_live_syms))) as pool:
            for sym, q_res in pool.map(_fetch_one_quote, priority_live_syms):
                live_quotes_map[sym] = q_res
    elif len(priority_live_syms) == 1:
        sym, q_res = _fetch_one_quote(priority_live_syms[0])
        live_quotes_map[sym] = q_res

    watchlist_quotes: List[Dict[str, Any]] = []
    movers: List[Dict[str, Any]] = []
    for item in wl_items:
        sym = item["canonical_symbol"]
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

    # 3. Real upcoming earnings countdown for watchlist + holdings (capped at priority set + holdings)
    radar_symbols = list(dict.fromkeys(list(holdings.keys()) + wl_symbols[:120]))
    earnings_radar = _load_earnings_radar(radar_symbols, holdings)

    crypto_cards: List[Dict[str, Any]] = []
    for spec in CRYPTO_PULSE_BENCHMARKS:
        sym = spec["symbol"]
        try:
            q = gateway.get_quote(sym, force_refresh=refresh)
        except Exception:  # noqa: BLE001
            q = {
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

    payload = {
        "as_of": datetime.now(timezone.utc).isoformat(),
        "cache_hit": False,
        "sessions": get_market_sessions(),
        "all_sessions": get_market_sessions(include_crypto=True),
        "vix_available": vix_available,
        "vix_level": vix_price,
        "market_regime": market_regime,
        "markets": markets_pulse,
        "crypto_pulse": crypto_cards,
        "watchlist": {
            "items": watchlist_quotes,
            "count": len(watchlist_quotes),
            "persisted": wl_data["persisted"],
            "updated_at": wl_data["updated_at"],
        },
        "movers": movers[:8],
        "earnings_radar": earnings_radar,
    }
    gateway.cache.set(cache_key, payload, ttl_seconds=60)
    return payload
