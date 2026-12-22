"""Personal watchlist persistence, paging and cache invalidation."""

from __future__ import annotations

import copy
import json
import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import event, text

import database
from data_gateway.gateway import gateway
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
from database import SessionLocal, ensure_intelligence_tables
from models.setting import AppSetting
from models.trade import PortfolioHolding

from .watchlist_catalog import (
    WATCHLIST_ROW_KEY,
    MAX_WATCHLIST_ITEMS,
    _looks_like_pending_entry,
    _normalize_pending_watchlist_entry,
    _normalize_watchlist_entry,
)

logger = logging.getLogger("intelligence.workbench_service")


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
    # 首次使用没有自选就是空：系统核心池 ≠ 个人自选。
    # 需要示例/完整目录时走显式 `merge_default_watchlist_catalog`，不在这里自动播种。
    return [], False, None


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
            return {
                "items": [],
                "count": 0,
                "total_count": 0,
                "loaded_count": 0,
                "offset": eff_offset,
                "limit": eff_limit,
                "next_offset": eff_offset,
                "has_more": False,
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
    """Load persisted personal multi-market watchlist (empty until the user adds or imports items)."""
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
        return {"items": [], "count": 0, "persisted": False, "updated_at": None}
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
