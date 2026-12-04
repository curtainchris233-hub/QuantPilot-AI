"""Strict point-in-time contracts for historical research and backtests.

These helpers answer one question only: *what was knowable at the evaluation
cutoff?*  A record's reporting period is never treated as its publication time,
and a later correction never retroactively changes an earlier research view.
Missing timestamps are excluded rather than guessed.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from data_gateway.pit_fundamentals import parse_utc_datetime


class PointInTimeError(ValueError):
    """Raised when a historical query lacks a valid cutoff."""


def normalize_cutoff(as_of_utc: Any) -> datetime:
    when = parse_utc_datetime(as_of_utc, end_of_day_if_date=True)
    if when is None:
        raise PointInTimeError(f"无效的 as_of 时间：{as_of_utc!r}")
    return when.astimezone(timezone.utc)


def _required_time(value: Any, field: str, record_id: Any) -> datetime:
    when = parse_utc_datetime(value)
    if when is None:
        raise PointInTimeError(f"{record_id!s} 缺少有效的 {field} 时间")
    return when.astimezone(timezone.utc)


def _knowledge_time(record: Mapping[str, Any]) -> Optional[datetime]:
    """Use publication first and settlement/availability as an additional fence."""
    published = parse_utc_datetime(
        record.get("published_at")
        or record.get("published_at_utc")
    )
    available = parse_utc_datetime(
        record.get("available_at")
        or record.get("available_at_utc")
        or record.get("ingested_at")
        or record.get("ingested_at_utc")
    )
    if published is None and available is None:
        return None
    if published is None:
        return available
    if available is None:
        return published
    return max(published, available)


def _period_key(record: Mapping[str, Any]) -> Tuple[str, str, str, str]:
    entity = str(record.get("entity_id") or record.get("symbol") or "").strip()
    dataset = str(record.get("dataset") or "").strip()
    period_end = str(record.get("period_end") or "").strip()
    logical_key = str(record.get("logical_key") or record.get("metric") or "value").strip()
    if not entity or not dataset:
        raise PointInTimeError("记录必须包含 entity_id/symbol 与 dataset")
    return entity, dataset, period_end, logical_key


def known_records_as_of(
    records: Iterable[Mapping[str, Any]],
    as_of_utc: Any,
) -> List[Dict[str, Any]]:
    """Return only records whose complete knowledge time is not after the cutoff."""
    cutoff = normalize_cutoff(as_of_utc)
    out: List[Dict[str, Any]] = []
    for record in records or ():
        known = _knowledge_time(record)
        if known is not None and known <= cutoff:
            out.append(dict(record))
    return out


def latest_known_observations_as_of(
    records: Iterable[Mapping[str, Any]],
    as_of_utc: Any,
) -> List[Dict[str, Any]]:
    """Select one latest-known revision per entity/dataset/period/logical metric."""
    visible = known_records_as_of(records, as_of_utc)
    latest: Dict[Tuple[str, str, str, str], Dict[str, Any]] = {}
    for record in visible:
        key = _period_key(record)
        known = _knowledge_time(record)
        assert known is not None
        previous = latest.get(key)
        if previous is None or known > _knowledge_time(previous):  # type: ignore[arg-type]
            latest[key] = record
    return sorted(
        latest.values(),
        key=lambda item: (
            str(item.get("entity_id") or item.get("symbol") or ""),
            str(item.get("dataset") or ""),
            str(item.get("period_end") or ""),
            str(item.get("logical_key") or item.get("metric") or "value"),
        ),
    )


def replay_registry_members_as_of(
    events: Sequence[Mapping[str, Any]],
    as_of_utc: Any,
) -> Dict[str, List[str]]:
    """Replay index/industry membership without using later announcements."""
    cutoff = normalize_cutoff(as_of_utc)
    applicable: List[Tuple[datetime, datetime, str, str, str]] = []
    for event in events or ():
        known = _knowledge_time(event)
        effective = parse_utc_datetime(event.get("effective_at") or event.get("effective_date"))
        if known is None or effective is None or known > cutoff or effective > cutoff:
            continue
        registry = str(event.get("registry") or event.get("dataset") or "").strip()
        symbol = str(event.get("symbol") or event.get("entity_id") or "").strip()
        action = str(event.get("action") or "IN").strip().upper()
        if not registry or not symbol:
            raise PointInTimeError("成员变更记录必须包含 registry 与 symbol")
        applicable.append((effective, known, registry, symbol, action))

    state: Dict[str, set[str]] = {}
    for _effective, _known, registry, symbol, action in sorted(applicable):
        bucket = state.setdefault(registry, set())
        if action in {"IN", "ADD", "ADDED"}:
            bucket.add(symbol)
        elif action in {"OUT", "REMOVE", "REMOVED"}:
            bucket.discard(symbol)
        else:
            raise PointInTimeError(f"无法识别的成员变更动作：{action}")
    return {registry: sorted(symbols) for registry, symbols in sorted(state.items())}


def latest_status_as_of(
    events: Sequence[Mapping[str, Any]],
    as_of_utc: Any,
    *,
    entity_id: str,
) -> Optional[Dict[str, Any]]:
    """Return the latest known lifecycle/status event for one entity."""
    cutoff = normalize_cutoff(as_of_utc)
    clean_entity = str(entity_id or "").strip()
    candidates: List[Tuple[datetime, datetime, Dict[str, Any]]] = []
    for event in events or ():
        event_entity = str(event.get("entity_id") or event.get("symbol") or "").strip()
        if event_entity != clean_entity:
            continue
        known = _knowledge_time(event)
        effective = parse_utc_datetime(event.get("effective_at") or event.get("effective_date"))
        if known is None or effective is None or known > cutoff or effective > cutoff:
            continue
        candidates.append((effective, known, dict(event)))
    if not candidates:
        return None
    return max(candidates, key=lambda item: (item[0], item[1]))[2]


def future_leakage_records(
    selected: Iterable[Mapping[str, Any]],
    as_of_utc: Any,
) -> List[Dict[str, Any]]:
    """Return selected records that were not actually knowable at the cutoff."""
    cutoff = normalize_cutoff(as_of_utc)
    violations: List[Dict[str, Any]] = []
    for record in selected or ():
        known = _knowledge_time(record)
        if known is None or known > cutoff:
            violations.append(dict(record))
    return violations


def assert_no_future_leakage(selected: Sequence[Mapping[str, Any]], as_of_utc: Any) -> None:
    violations = future_leakage_records(selected, as_of_utc)
    if violations:
        ids = ", ".join(str(item.get("record_id") or "unknown") for item in violations[:5])
        raise PointInTimeError(f"历史视图包含截止时间之后才可知的记录：{ids}")


def preserve_missing_value(value: Any) -> Any:
    """Keep missing financial values as None; genuine zero remains zero."""
    return value
