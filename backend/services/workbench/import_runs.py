"""Watchlist import transactions, previews and run history."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from data_gateway.gateway import gateway
from database import SessionLocal, ensure_intelligence_tables
from models.setting import AppSetting

from .groups import WATCHLIST_GROUPS_ROW_KEY, _load_groups_state
from .import_parser import (
    WATCHLIST_IMPORT_RUNS_INDEX_KEY,
    WATCHLIST_IMPORT_RUN_KEY_PREFIX,
    MAX_WATCHLIST_IMPORT_RUNS,
    DEFAULT_WATCHLIST_IMPORT_BATCH_SIZE,
    _WATCHLIST_IMPORT_LOCK,
    WatchlistImportError,
    _new_import_counts,
    _clamp_import_batch_size,
    _clean_import_text,
    _resolve_import_hashes,
    _normalize_import_payload,
    _validate_import_source,
)
from .import_plan import _build_import_plan
from .watchlist import _load_watchlist_state
from .watchlist_catalog import WATCHLIST_ROW_KEY

logger = logging.getLogger("intelligence.workbench_service")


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
