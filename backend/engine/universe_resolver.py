"""Unified Universe Resolver bridging 708 Longbridge Watchlist stocks & 19 thematic groups.

Allows Screener, Pattern Radar, Signal Hub, DSL Cross-Section Evaluator, and Strategy
Backtester to target:
- `watchlist:all` (all active user Watchlist symbols, seeded with 708 Longbridge multi-market symbols)
- `group:<group_id>` or `group:<group_name>` (any of the 19 thematic Longbridge groups or user custom groups)
- `pool:US` / `pool:CN` / `pool:HK` / `pool:CRYPTO` (classic market pools)
- `theme:<theme_id>` (classic theme pools)
- Explicit custom symbol lists
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity

logger = logging.getLogger(__name__)

SOURCE_CUSTOM = "custom"
SOURCE_WATCHLIST_ALL = "watchlist_all"
SOURCE_WATCHLIST_GROUP = "watchlist_group"
SOURCE_MARKET_POOL = "market_pool"
SOURCE_THEME_POOL = "theme_pool"


def _canonicalize_unique(raw_symbols: Sequence[str], *, limit: Optional[int] = 200) -> List[str]:
    """Canonicalize + de-duplicate while preserving first-seen order.

    ``limit=None`` resolves the complete pool so callers can report the real
    denominator instead of silently stopping at an arbitrary cut.
    """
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
        if limit is not None and len(out) >= limit:
            break
    return out


@dataclass(frozen=True)
class UniverseCandidates:
    """Complete, untruncated candidate set behind one universe reference."""

    raw_symbols: Tuple[str, ...]
    raw_count: int
    normalized_ref: str
    label_zh: str
    base_name_zh: str
    name_map: Dict[str, str]
    source: str

    @property
    def normalized_count(self) -> int:
        return len(self.raw_symbols)


def scoped_label(cands: UniverseCandidates, resolved_count: int) -> str:
    """Return a label that always discloses truncation instead of hiding it."""
    if resolved_count >= cands.normalized_count:
        return cands.label_zh
    return f"{cands.base_name_zh}（显式限制前 {resolved_count} / 共 {cands.raw_count} 只）"


def list_all_universe_options() -> Dict[str, Any]:
    """Return Watchlist summary + all 19+ Watchlist groups for unified dropdown selectors."""
    from intelligence.workbench_service import get_watchlist, list_watchlist_groups

    wl = get_watchlist() or {}
    items = wl.get("items") or []
    groups_payload = list_watchlist_groups() or {}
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


def collect_universe_candidates(
    *,
    universe_ref: Optional[str] = None,
    custom_symbols: Optional[Sequence[str]] = None,
) -> UniverseCandidates:
    """Resolve a universe reference into its complete candidate set (no truncation)."""
    from intelligence.workbench_service import get_watchlist, list_watchlist_groups

    wl = get_watchlist() or {}
    wl_items = wl.get("items") or []
    name_map: Dict[str, str] = {}
    for it in wl_items:
        c = str(it.get("canonical_symbol") or it.get("symbol") or "").upper()
        if c:
            name_map[c] = str(it.get("name") or c)

    if custom_symbols:
        raw_entries = [str(s) for s in custom_symbols if str(s or "").strip()]
        syms = _canonicalize_unique(raw_entries, limit=None)
        return UniverseCandidates(
            raw_symbols=tuple(syms),
            raw_count=len(raw_entries),
            normalized_ref="custom",
            label_zh=f"自定义标的池（{len(syms)} 只）",
            base_name_zh="自定义标的池",
            name_map=name_map,
            source=SOURCE_CUSTOM,
        )

    ref = str(universe_ref or "").strip()
    ref_low = ref.lower()

    # 1. All Watchlist (complete pool; callers decide whether to truncate)
    if ref_low in ("watchlist:all", "watchlist", "all_watchlist"):
        raw = [str(it.get("canonical_symbol") or it.get("symbol") or "") for it in wl_items]
        syms = _canonicalize_unique(raw, limit=None)
        source_identity_count = sum(1 for it in wl_items if it.get("source_rank") is not None)
        additional_count = max(0, len(wl_items) - source_identity_count)
        return UniverseCandidates(
            raw_symbols=tuple(syms),
            raw_count=len(raw),
            normalized_ref="watchlist:all",
            label_zh=(
                f"全部自选池（全量 {len(syms)} 只；"
                f"源身份 {source_identity_count} 只 + 本地额外 {additional_count} 只）"
            ),
            base_name_zh="全部自选池",
            name_map=name_map,
            source=SOURCE_WATCHLIST_ALL,
        )

    # 2. Specific Watchlist Group by ID or name (`group:12` or `group:02｜半导体与存储`)
    if ref_low.startswith("group:"):
        target = ref[6:].strip()
        groups_raw = (list_watchlist_groups() or {}).get("groups") or []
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
            group_raw = [str(s) for s in (matched.get("symbols") or []) if str(s or "").strip()]
            syms = _canonicalize_unique(group_raw, limit=None)
            group_name = str(matched.get("name") or target)
            return UniverseCandidates(
                raw_symbols=tuple(syms),
                raw_count=len(group_raw),
                normalized_ref=f"group:{matched['id']}",
                label_zh=group_name,
                base_name_zh=group_name,
                name_map=name_map,
                source=SOURCE_WATCHLIST_GROUP,
            )
        raise ValueError(f"未找到指定的自选分组：{target}")

    # 3. Classic Market / Theme Pools fallback (from api.screener)
    from api.screener import MARKET_POOLS, THEME_POOLS

    key = ref[5:].strip() if ref_low.startswith("pool:") else (ref[6:].strip() if ref_low.startswith("theme:") else ref)
    key_u = key.upper()
    if key_u in MARKET_POOLS:
        pool = MARKET_POOLS[key_u]
        pool_raw = [str(s) for s in pool["symbols"] if str(s or "").strip()]
        syms = _canonicalize_unique(pool_raw, limit=None)
        return UniverseCandidates(
            raw_symbols=tuple(syms),
            raw_count=len(pool_raw),
            normalized_ref=f"pool:{key_u}",
            label_zh=str(pool["label_zh"]),
            base_name_zh=str(pool["label_zh"]),
            name_map=name_map,
            source=SOURCE_MARKET_POOL,
        )
    if key.lower() in THEME_POOLS:
        pool = THEME_POOLS[key.lower()]
        theme_raw = [str(s) for s in pool["symbols"] if str(s or "").strip()]
        syms = _canonicalize_unique(theme_raw, limit=None)
        return UniverseCandidates(
            raw_symbols=tuple(syms),
            raw_count=len(theme_raw),
            normalized_ref=f"theme:{key.lower()}",
            label_zh=str(pool["label_zh"]),
            base_name_zh=str(pool["label_zh"]),
            name_map=name_map,
            source=SOURCE_THEME_POOL,
        )

    # Default to first core Watchlist group if available, otherwise US core pool
    groups_raw = (list_watchlist_groups() or {}).get("groups") or []
    if groups_raw:
        first_g = groups_raw[0]
        group_raw = [str(s) for s in (first_g.get("symbols") or []) if str(s or "").strip()]
        syms = _canonicalize_unique(group_raw, limit=None)
        if syms:
            group_name = str(first_g.get("name") or "核心投资池")
            return UniverseCandidates(
                raw_symbols=tuple(syms),
                raw_count=len(group_raw),
                normalized_ref=f"group:{first_g['id']}",
                label_zh=group_name,
                base_name_zh=group_name,
                name_map=name_map,
                source=SOURCE_WATCHLIST_GROUP,
            )

    fallback_raw = [str(s) for s in MARKET_POOLS["US"]["symbols"] if str(s or "").strip()]
    syms = _canonicalize_unique(fallback_raw, limit=None)
    return UniverseCandidates(
        raw_symbols=tuple(syms),
        raw_count=len(fallback_raw),
        normalized_ref="pool:US",
        label_zh=str(MARKET_POOLS["US"]["label_zh"]),
        base_name_zh=str(MARKET_POOLS["US"]["label_zh"]),
        name_map=name_map,
        source=SOURCE_MARKET_POOL,
    )


def resolve_universe(
    *,
    universe_ref: Optional[str] = None,
    custom_symbols: Optional[Sequence[str]] = None,
    max_symbols: Optional[int] = 80,
) -> Tuple[List[str], str, str, Dict[str, str]]:
    """Resolve universe target into `(symbols, normalized_ref, label_zh, name_map)`.

    Backward-compatible wrapper. Truncation is always disclosed in the label.
    New code should use `engine.universe_scope.resolve_universe_scope` so the
    requested / normalized / computed / excluded counts are all reported.
    """
    cands = collect_universe_candidates(universe_ref=universe_ref, custom_symbols=custom_symbols)
    syms = list(cands.raw_symbols)
    if max_symbols is not None:
        syms = syms[: max(0, int(max_symbols))]
    return syms, cands.normalized_ref, scoped_label(cands, len(syms)), cands.name_map


__all__ = [
    "SOURCE_CUSTOM",
    "SOURCE_MARKET_POOL",
    "SOURCE_THEME_POOL",
    "SOURCE_WATCHLIST_ALL",
    "SOURCE_WATCHLIST_GROUP",
    "UniverseCandidates",
    "collect_universe_candidates",
    "list_all_universe_options",
    "resolve_universe",
    "scoped_label",
]
