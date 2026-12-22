"""Named watchlist groups and starter catalog merging."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
from database import SessionLocal, ensure_intelligence_tables
from models.setting import AppSetting

from .watchlist import get_watchlist, _persist_watchlist, add_watchlist_item
from .watchlist_catalog import (
    MAX_WATCHLIST_ITEMS,
    MAX_WATCHLIST_GROUPS,
    MAX_GROUP_SYMBOLS,
    DEFAULT_STARTER_WATCHLIST,
    DEFAULT_STARTER_GROUPS,
    _normalize_watchlist_entry,
)

logger = logging.getLogger("intelligence.workbench_service")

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
    # 首次使用没有个人分组就是空；系统目录分组只在显式导入时创建。
    return [], False, None


def _load_custom_groups_raw() -> Tuple[List[Dict[str, Any]], bool, Optional[str]]:
    ensure_intelligence_tables()
    db = SessionLocal()
    try:
        return _load_groups_state(db)
    except Exception as exc:
        logger.warning("Failed to load personal_watchlist_groups: %s", exc)
        return [], False, None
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
