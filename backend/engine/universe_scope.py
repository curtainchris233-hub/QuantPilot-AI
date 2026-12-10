"""Unified universe scope contract.

One rule must resolve to one scope. Screening, backtesting, alerting and virtual
paper runs previously each hard-coded their own symbol ceiling (35 / 40 / 45 /
120), so the same rule could select a different symbol depending on which page
the user opened. This module makes the scope an explicit, serializable part of
the rule and reports every number a user needs to verify it:

- what was requested (`scope_mode` + `requested_limit`)
- what the reference actually contains (`raw_count`, `normalized_count`)
- what was computed (`resolved_count`, `members`, `members_hash`)
- what was left out (`excluded_by_limit`, `truncated`)

Silent truncation is never allowed. A full-pool request that exceeds the
capability ceiling is rejected with `ScopeLimitExceeded` instead of returning a
partial result under a "full pool" label.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from engine.universe_resolver import (
    UniverseCandidates,
    collect_universe_candidates,
    scoped_label,
)

SCOPE_MODE_FULL = "full"
SCOPE_MODE_LIMITED = "limited"
VALID_SCOPE_MODES: Tuple[str, ...] = (SCOPE_MODE_FULL, SCOPE_MODE_LIMITED)

# Default declared scope: small enough that every entry point can honour it.
DEFAULT_SCOPE_LIMIT = 35
# Product-wide capability ceiling. Anything above is refused, never truncated.
MAX_SCOPE_LIMIT = 200

_MODE_ALIASES = {
    "full": SCOPE_MODE_FULL,
    "all": SCOPE_MODE_FULL,
    "全量": SCOPE_MODE_FULL,
    "limited": SCOPE_MODE_LIMITED,
    "limit": SCOPE_MODE_LIMITED,
    "top": SCOPE_MODE_LIMITED,
    "限定": SCOPE_MODE_LIMITED,
}


class ScopeLimitExceeded(ValueError):
    """Raised when a requested scope cannot be computed as declared."""

    code = "SCOPE_LIMIT_EXCEEDED"

    def __init__(self, message: str, *, detail: Optional[Mapping[str, Any]] = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail = dict(detail or {})


def _hash_members(members: Sequence[str]) -> str:
    payload = "\n".join(str(m) for m in members)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def normalize_scope_request(
    scope_mode: Any = None,
    scope_limit: Any = None,
    *,
    fallback_mode: str = SCOPE_MODE_LIMITED,
    fallback_limit: int = DEFAULT_SCOPE_LIMIT,
    ceiling: int = MAX_SCOPE_LIMIT,
) -> Tuple[str, Optional[int]]:
    """Normalize a declared scope into `(mode, limit)` with explicit validation."""
    mode_raw = str(scope_mode or "").strip().lower()
    has_limit = scope_limit is not None and scope_limit != ""

    if mode_raw:
        mode = _MODE_ALIASES.get(mode_raw)
        if mode is None:
            raise ValueError(f"未知的范围模式：{scope_mode}（可选 full 或 limited）。")
    else:
        mode = SCOPE_MODE_LIMITED if has_limit else fallback_mode

    if not has_limit:
        if mode == SCOPE_MODE_FULL:
            return mode, None
        return mode, max(1, int(fallback_limit))

    if mode == SCOPE_MODE_FULL:
        raise ValueError("全量模式（scope_mode=full）不能再设置范围上限，请去掉 scope_limit 或改用 limited。")

    try:
        limit = int(scope_limit)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"范围上限必须是整数，当前收到：{scope_limit}") from exc
    if limit < 1:
        raise ValueError("范围上限必须大于等于 1。")
    if limit > ceiling:
        raise ScopeLimitExceeded(
            f"请求范围 {limit} 只超出当前能力上限 {ceiling} 只；请缩小范围或改用全量模式并确认标的池规模。",
            detail={"requested_limit": limit, "capability_ceiling": ceiling},
        )
    return SCOPE_MODE_LIMITED, limit


@dataclass(frozen=True)
class UniverseScope:
    """Everything a user needs to verify which symbols a rule actually saw."""

    requested_ref: str
    normalized_ref: str
    source: str
    scope_mode: str
    requested_limit: Optional[int]
    capability_ceiling: int
    raw_count: int
    normalized_count: int
    resolved_count: int
    excluded_by_limit: int
    truncated: bool
    label_zh: str
    scope_statement_zh: str
    members: Tuple[str, ...]
    members_hash: str
    normalized_hash: str
    resolved_at: str
    name_map: Dict[str, str] = field(default_factory=dict, repr=False, compare=False)

    @property
    def scope_id(self) -> str:
        return self.members_hash[:16]

    def to_dict(self, *, include_members: bool = True) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "scope_id": self.scope_id,
            "requested_ref": self.requested_ref,
            "normalized_ref": self.normalized_ref,
            "source": self.source,
            "scope_mode": self.scope_mode,
            "requested_limit": self.requested_limit,
            "capability_ceiling": self.capability_ceiling,
            "raw_count": self.raw_count,
            "normalized_count": self.normalized_count,
            "resolved_count": self.resolved_count,
            "excluded_by_limit": self.excluded_by_limit,
            "truncated": self.truncated,
            "label_zh": self.label_zh,
            "scope_statement_zh": self.scope_statement_zh,
            "members_hash": self.members_hash,
            "normalized_hash": self.normalized_hash,
            "resolved_at": self.resolved_at,
        }
        if include_members:
            data["members"] = list(self.members)
        return data


def _scope_statement(
    *,
    mode: str,
    limit: Optional[int],
    normalized_count: int,
    resolved_count: int,
    excluded: int,
) -> str:
    if mode == SCOPE_MODE_FULL:
        return f"全量范围：标的池共 {normalized_count} 只，全部参与计算（未截断）。"
    if excluded > 0:
        return (
            f"限定范围：请求前 {limit} 只 / 标的池共 {normalized_count} 只，"
            f"实际计算 {resolved_count} 只，因限额排除 {excluded} 只。"
        )
    return (
        f"限定范围：请求前 {limit} 只，标的池实际共 {normalized_count} 只，"
        f"全部参与计算（未截断）。"
    )


def resolve_universe_scope(
    *,
    universe_ref: Optional[str] = None,
    custom_symbols: Optional[Sequence[str]] = None,
    scope_mode: Any = None,
    scope_limit: Any = None,
    fallback_mode: str = SCOPE_MODE_LIMITED,
    fallback_limit: int = DEFAULT_SCOPE_LIMIT,
    ceiling: int = MAX_SCOPE_LIMIT,
    candidates: Optional[UniverseCandidates] = None,
) -> UniverseScope:
    """Resolve a declared scope into a verifiable `UniverseScope`.

    `candidates` lets callers (and tests) inject an already-collected pool so a
    frozen snapshot can be re-resolved without touching the live watchlist.
    """
    mode, limit = normalize_scope_request(
        scope_mode,
        scope_limit,
        fallback_mode=fallback_mode,
        fallback_limit=fallback_limit,
        ceiling=ceiling,
    )
    cands = candidates or collect_universe_candidates(
        universe_ref=universe_ref,
        custom_symbols=custom_symbols,
    )
    normalized = list(cands.raw_symbols)

    if mode == SCOPE_MODE_FULL:
        if len(normalized) > ceiling:
            raise ScopeLimitExceeded(
                f"全量范围需要 {len(normalized)} 只标的，超出当前能力上限 {ceiling} 只；"
                "请缩小标的池，或显式设置范围上限后重试。",
                detail={
                    "scope_mode": SCOPE_MODE_FULL,
                    "normalized_count": len(normalized),
                    "capability_ceiling": ceiling,
                    "normalized_ref": cands.normalized_ref,
                },
            )
        members = normalized
    else:
        members = normalized[: int(limit or 0)]

    resolved_count = len(members)
    excluded = max(0, cands.normalized_count - resolved_count)
    return UniverseScope(
        requested_ref=str(universe_ref or ("custom" if custom_symbols else "")),
        normalized_ref=cands.normalized_ref,
        source=cands.source,
        scope_mode=mode,
        requested_limit=limit,
        capability_ceiling=ceiling,
        raw_count=cands.raw_count,
        normalized_count=cands.normalized_count,
        resolved_count=resolved_count,
        excluded_by_limit=excluded,
        truncated=excluded > 0,
        label_zh=scoped_label(cands, resolved_count),
        scope_statement_zh=_scope_statement(
            mode=mode,
            limit=limit,
            normalized_count=cands.normalized_count,
            resolved_count=resolved_count,
            excluded=excluded,
        ),
        members=tuple(members),
        members_hash=_hash_members(members),
        normalized_hash=_hash_members(normalized),
        resolved_at=datetime.now(timezone.utc).isoformat(),
        name_map=dict(cands.name_map),
    )


def scope_declaration_from_spec(spec: Any) -> Tuple[Optional[str], Optional[int]]:
    """Read the declared scope out of a DSL spec (mapping or JSON string)."""
    data: Any = spec
    if isinstance(spec, str):
        text = spec.strip()
        if not text:
            return None, None
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return None, None
    if not isinstance(data, Mapping):
        return None, None
    mode = data.get("scope_mode")
    limit = data.get("scope_limit")
    return (
        str(mode).strip() if mode not in (None, "") else None,
        limit if limit not in (None, "") else None,
    )


def resolve_scope_for_spec(
    spec: Any,
    *,
    universe_ref: Optional[str] = None,
    custom_symbols: Optional[Sequence[str]] = None,
    fallback_mode: str = SCOPE_MODE_LIMITED,
    fallback_limit: int = DEFAULT_SCOPE_LIMIT,
    ceiling: int = MAX_SCOPE_LIMIT,
) -> UniverseScope:
    """Resolve the scope declared inside a rule spec, falling back to the entry default."""
    mode, limit = scope_declaration_from_spec(spec)
    return resolve_universe_scope(
        universe_ref=universe_ref,
        custom_symbols=custom_symbols,
        scope_mode=mode,
        scope_limit=limit,
        fallback_mode=fallback_mode,
        fallback_limit=fallback_limit,
        ceiling=ceiling,
    )


__all__ = [
    "DEFAULT_SCOPE_LIMIT",
    "MAX_SCOPE_LIMIT",
    "SCOPE_MODE_FULL",
    "SCOPE_MODE_LIMITED",
    "ScopeLimitExceeded",
    "UniverseScope",
    "VALID_SCOPE_MODES",
    "normalize_scope_request",
    "resolve_scope_for_spec",
    "resolve_universe_scope",
    "scope_declaration_from_spec",
]
