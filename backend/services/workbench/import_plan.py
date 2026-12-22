"""Dry-run plans for watchlist items and group membership."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity

from .groups import _slugify_group_id
from .import_parser import (
    _SUPPORTED_SOURCE_MARKETS,
    _UNSUPPORTED_INSTRUMENT_TYPES,
    _UNSUPPORTED_MAPPING_STATUSES,
    IMPORT_STATUS_NEW,
    IMPORT_STATUS_EXISTS,
    IMPORT_STATUS_UNRESOLVED,
    IMPORT_STATUS_PENDING_QUOTE,
    IMPORT_STATUS_INVALID,
    IMPORT_STATUS_DUPLICATE,
    WatchlistImportError,
    _new_import_counts,
    _bump_import_counts,
    _clean_import_text,
    _clean_import_names,
    _as_import_float,
    _as_import_int,
    _resolve_import_hashes,
    _source_identity_key,
    _watchlist_identity_indexes,
    _validate_import_source,
)
from .watchlist_catalog import (
    MAX_WATCHLIST_ITEMS,
    MAX_WATCHLIST_GROUPS,
    MAX_GROUP_SYMBOLS,
    BUILTIN_DEFAULT_GROUP_IDS,
    _pending_reason_zh,
    _normalize_pending_watchlist_entry,
    _normalize_watchlist_entry,
)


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
