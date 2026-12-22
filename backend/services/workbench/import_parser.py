"""Watchlist file parsing, source validation and item identities."""

from __future__ import annotations

import hashlib
import json
import math
import threading
from typing import Any, Dict, List, Optional, Tuple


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
