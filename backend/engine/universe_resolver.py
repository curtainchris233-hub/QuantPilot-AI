"""Unified Universe Resolver bridging the active watchlist and its groups.

Allows Screener, Pattern Radar, Signal Hub, DSL Cross-Section Evaluator, and Strategy
Backtester to target:
- `watchlist:all` (all active user Watchlist symbols, or the public sample catalog for new users)
- `group:<group_id>` or `group:<group_name>` (any watchlist group, including imported groups)
- `pool:US` / `pool:CN` / `pool:HK` / `pool:CRYPTO` (classic market pools)
- `theme:<theme_id>` (classic theme pools)
- Explicit custom symbol lists
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple

from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity

logger = logging.getLogger(__name__)

PUBLIC_UNIVERSE_PREFIXES = ("pool:", "theme:")


def is_public_universe_ref(universe_ref: Optional[str]) -> bool:
    """Return whether a persisted universe reference is owned by the public catalog.

    Watchlists, groups, custom symbol lists, and any unrecognized references are
    owner-scoped by default and must never be published to anonymous callers.
    """
    ref = str(universe_ref or "").strip().lower()
    return any(ref.startswith(prefix) for prefix in PUBLIC_UNIVERSE_PREFIXES)


def _canonicalize_unique(raw_symbols: Sequence[str], *, limit: int = 200) -> List[str]:
    out: List[str] = []
    seen = set()
    for raw in raw_symbols:
        text = str(raw or "").strip()
        if not text:
            continue
        try:
            canon = resolve_symbol_identity(text)["canonical"]
        except InvalidSymbolError:
            canon = text.upper()
        if canon not in seen:
            seen.add(canon)
            out.append(canon)
        if len(out) >= limit:
            break
    return out


def list_all_universe_options(*, public_only: bool = False) -> Dict[str, Any]:
    """Return the active watchlist summary and groups for unified selectors.

    Anonymous callers receive only the repository's fixed public sample. They
    must never cause a read of the persisted personal watchlist or its groups.
    """
    if public_only:
        from intelligence.workbench_service import (
            get_public_watchlist,
            list_public_watchlist_groups,
        )

        wl = get_public_watchlist() or {}
        groups_payload = list_public_watchlist_groups() or {}
    else:
        from intelligence.workbench_service import get_watchlist, list_watchlist_groups

        wl = get_watchlist() or {}
        groups_payload = list_watchlist_groups() or {}
    items = wl.get("items") or []
    groups_raw = groups_payload.get("groups") or []

    groups_out: List[Dict[str, Any]] = []
    for g in groups_raw:
        syms = g.get("symbols") or []
        gid = g.get("id")
        name = str(g.get("name") or f"分组 #{gid}")
        groups_out.append(
            {
                "id": f"group:{gid}",
                "group_id": gid,
                "label_zh": name,
                "count": len(syms),
                "symbols": syms,
                "description_zh": str(g.get("description") or f"{name}（{len(syms)} 只标的）"),
            }
        )

    return {
        "watchlist_total": len(items),
        "watchlist_groups": groups_out,
    }


def resolve_universe(
    *,
    universe_ref: Optional[str] = None,
    custom_symbols: Optional[Sequence[str]] = None,
    max_symbols: int = 80,
    public_only: bool = False,
) -> Tuple[List[str], str, str, Dict[str, str]]:
    """Resolve universe target into `(symbols, normalized_ref, label_zh, name_map)`."""
    if public_only:
        from intelligence.workbench_service import (
            get_public_watchlist,
            list_public_watchlist_groups,
        )

        wl = get_public_watchlist() or {}

        def _groups() -> Dict[str, Any]:
            return list_public_watchlist_groups() or {}
    else:
        from intelligence.workbench_service import get_watchlist, list_watchlist_groups

        wl = get_watchlist() or {}

        def _groups() -> Dict[str, Any]:
            return list_watchlist_groups() or {}

    wl_items = wl.get("items") or []
    name_map: Dict[str, str] = {}
    for it in wl_items:
        c = str(it.get("canonical_symbol") or it.get("symbol") or "").upper()
        if c:
            name_map[c] = str(it.get("name") or c)

    if custom_symbols:
        syms = _canonicalize_unique(custom_symbols, limit=max_symbols)
        return syms, "custom", f"自定义标的池（{len(syms)} 只）", name_map

    ref = str(universe_ref or "").strip()
    ref_low = ref.lower()

    # 1. All Watchlist — capped cleanly by max_symbols when scanning live
    if ref_low in ("watchlist:all", "watchlist", "all_watchlist"):
        raw = [str(it.get("canonical_symbol") or it.get("symbol") or "") for it in wl_items]
        syms = _canonicalize_unique(raw, limit=max_symbols)
        source_identity_count = sum(1 for it in wl_items if it.get("source_rank") is not None)
        additional_count = max(0, len(wl_items) - source_identity_count)
        if len(syms) < len(raw) or len(raw) > max_symbols:
            label = f"全部自选池（显式限制前 {len(syms)} / 共 {len(raw)} 只）"
        else:
            label = (
                f"全部自选池（全量 {len(syms)} 只；"
                f"源身份 {source_identity_count} 只 + 本地额外 {additional_count} 只）"
            )
        return syms, "watchlist:all", label, name_map

    # 2. Specific Watchlist Group by ID or name (`group:<id>` or `group:<name>`)
    if ref_low.startswith("group:"):
        target = ref[6:].strip()
        groups_raw = _groups().get("groups") or []
        matched = None
        for g in groups_raw:
            if str(g.get("id")) == target or str(g.get("name") or "").strip() == target:
                matched = g
                break
        if matched is None:
            # Fuzzy prefix match on group name (e.g. `02｜半导体` or `半导体`)
            for g in groups_raw:
                if target and target.lower() in str(g.get("name") or "").lower():
                    matched = g
                    break
        if matched is not None:
            syms = _canonicalize_unique(matched.get("symbols") or [], limit=max_symbols)
            return syms, f"group:{matched['id']}", str(matched.get("name") or target), name_map
        raise ValueError(f"未找到指定的自选分组：{target}")

    # 3. Classic Market / Theme Pools fallback (from api.screener)
    from api.screener import MARKET_POOLS, THEME_POOLS

    key = ref[5:].strip() if ref_low.startswith("pool:") else (ref[6:].strip() if ref_low.startswith("theme:") else ref)
    key_u = key.upper()
    if key_u in MARKET_POOLS:
        pool = MARKET_POOLS[key_u]
        syms = _canonicalize_unique(pool["symbols"], limit=max_symbols)
        return syms, f"pool:{key_u}", pool["label_zh"], name_map
    if key.lower() in THEME_POOLS:
        pool = THEME_POOLS[key.lower()]
        syms = _canonicalize_unique(pool["symbols"], limit=max_symbols)
        return syms, f"theme:{key.lower()}", pool["label_zh"], name_map

    # Default to first core Watchlist group if available, otherwise US core pool
    groups_raw = _groups().get("groups") or []
    if groups_raw:
        first_g = groups_raw[0]
        syms = _canonicalize_unique(first_g.get("symbols") or [], limit=max_symbols)
        if syms:
            return syms, f"group:{first_g['id']}", str(first_g.get("name") or "核心投资池"), name_map

    syms = _canonicalize_unique(MARKET_POOLS["US"]["symbols"], limit=max_symbols)
    return syms, "pool:US", MARKET_POOLS["US"]["label_zh"], name_map
