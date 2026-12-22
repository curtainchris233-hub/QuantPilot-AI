"""Storage inspection, provider health and local backfill jobs."""

from __future__ import annotations

import json
import logging
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import text

from data_gateway.contracts import get_provider_capability_catalog
from data_gateway.symbols import resolve_symbol_identity
from jobs.runner import PROCESS_RUN_ID, compute_frozen_input_sha256
from models.local_job import LocalResearchJob
from models.market_manifest import ParquetSnapshotManifest
from storage.local_market_store import normalize_snapshot_interval

from .catalog import DEFAULT_CORE_WATCH_UNIVERSE, _CANCELLABLE_STATUSES, _TERMINAL_STATUSES
from .market_analysis import _utc_iso_now, _normalize_market_filter, _infer_instrument_info

logger = logging.getLogger("services.v2_workbench_service")


class DataManagerMixin:
    # -----------------------------------------------------------------------
    # Endpoint 4: GET /api/v2/data-manager/overview
    # -----------------------------------------------------------------------

    def _inspect_sqlite_storage(self) -> Dict[str, Any]:
        eng = self._get_engine()
        dialect = str(getattr(eng.dialect, "name", "") or "unknown").lower()
        db_bytes = 0
        wal_bytes = 0
        shm_bytes = 0
        journal_mode = "unknown"
        wal_enabled = False
        table_count = 0
        manifest_count = 0
        integrity_status = "UNKNOWN"

        if dialect == "sqlite":
            db_name = getattr(eng.url, "database", None)
            if db_name and db_name != ":memory:" and not str(db_name).startswith("file::memory:"):
                db_path = Path(str(db_name)).expanduser().resolve()
                if db_path.is_file():
                    db_bytes = int(db_path.stat().st_size)
                wal_path = Path(f"{db_path}-wal")
                if wal_path.is_file():
                    wal_bytes = int(wal_path.stat().st_size)
                shm_path = Path(f"{db_path}-shm")
                if shm_path.is_file():
                    shm_bytes = int(shm_path.stat().st_size)

            try:
                with eng.connect() as conn:
                    jm_row = conn.execute(text("PRAGMA journal_mode")).fetchone()
                    if jm_row and jm_row[0] is not None:
                        journal_mode = str(jm_row[0]).strip().lower()
                        wal_enabled = journal_mode == "wal"
                    tbl_row = conn.execute(
                        text("SELECT COUNT(*) FROM sqlite_master WHERE type='table'")
                    ).fetchone()
                    if tbl_row and tbl_row[0] is not None:
                        table_count = int(tbl_row[0])
                    qc_row = conn.execute(text("PRAGMA quick_check")).fetchone()
                    if qc_row and qc_row[0] is not None:
                        integrity_status = str(qc_row[0]).strip().upper()
            except Exception as exc:
                logger.warning("SQLite storage inspection error: %s", exc)
                raise
        else:
            table_count = len(self._existing_tables())

        if "parquet_snapshot_manifests" in self._existing_tables():
            db = self._open_session()
            try:
                manifest_count = int(
                    db.query(ParquetSnapshotManifest)
                    .filter(ParquetSnapshotManifest.is_latest.is_(True))
                    .count()
                )
            finally:
                db.close()

        return {
            "dialect": dialect,
            "db_bytes": db_bytes,
            "wal_bytes": wal_bytes,
            "shm_bytes": shm_bytes,
            "total_bytes": db_bytes + wal_bytes + shm_bytes,
            "journal_mode": journal_mode,
            "wal_enabled": wal_enabled,
            "table_count": table_count,
            "manifest_count": manifest_count,
            "integrity_status": integrity_status,
        }

    def _collect_storage(self) -> Dict[str, Any]:
        inventory = self._get_store().get_storage_inventory()
        if inventory.get("scan_errors"):
            raise RuntimeError("Incomplete Parquet inventory")

        partitions: List[Dict[str, Any]] = []
        for grp in inventory.get("groups") or []:
            partitions.append(
                {
                    "market": grp["market"],
                    "timeframe": grp["timeframe"],
                    "files": int(grp["file_count"]),
                    "rows": int(grp["row_count"]),
                    "bytes": int(grp["total_bytes"]),
                    "symbols": list(grp.get("symbols") or []),
                    "symbol_count": int(grp["symbol_count"]),
                    "date_range": dict(grp.get("date_range") or {"start": None, "end": None}),
                    "missing_day_gaps": list(grp.get("missing_day_gaps") or []),
                    "missing_day_gap_count": int(grp.get("missing_day_gap_count") or 0),
                    "missing_days_total": int(grp.get("missing_days_total") or 0),
                }
            )

        return {
            "parquet_storage": {
                "engine": str(inventory.get("engine") or "polars"),
                "scanned_at_utc": inventory.get("scanned_at_utc"),
                "total_files": int(inventory.get("total_file_count") or 0),
                "total_rows": int(inventory.get("total_rows") or 0),
                "total_bytes": int(inventory.get("total_bytes") or 0),
                "total_symbols": int(inventory.get("total_symbols") or 0),
                "archive_files": int(inventory.get("archive_file_count") or 0),
                "archive_bytes": int(inventory.get("archive_total_bytes") or 0),
                "missing_day_gap_count": int(inventory.get("missing_day_gap_count") or 0),
                "partitions": partitions,
            },
            "sqlite_storage": self._inspect_sqlite_storage(),
        }

    def get_data_manager_overview(self) -> Dict[str, Any]:
        """Serve the provider catalog immediately, even on the first disk scan."""
        status = self.storage_cache.get()
        storage = status.value or {}
        tier0_active: List[Dict[str, Any]] = []
        tier1_prewired: List[Dict[str, Any]] = []
        for cap in get_provider_capability_catalog().values():
            card = cap.to_dict()
            card["monthly_cost"] = "$0/月"
            if cap.active_in_tier0:
                tier0_active.append(card)
            else:
                tier1_prewired.append(card)
        return {
            "as_of_utc": _utc_iso_now(),
            "offline_ready": status.value is not None,
            "computing": status.computing,
            "last_success_at": status.last_success_at,
            "last_error": "本机存储盘点失败，请稍后重试。" if status.last_error else None,
            "parquet_storage": storage.get("parquet_storage"),
            "sqlite_storage": storage.get("sqlite_storage"),
            "tier0_active": tier0_active,
            "tier1_prewired": tier1_prewired,
            "provider_contracts": {
                "tier0_active": tier0_active,
                "tier1_prewired": tier1_prewired,
                "total_providers": len(tier0_active) + len(tier1_prewired),
            },
        }

    # -----------------------------------------------------------------------
    # Endpoints 5-7: Backfill Queue, List Jobs, Cancel Job
    # -----------------------------------------------------------------------

    @staticmethod
    def _serialize_job_row(row: LocalResearchJob) -> Dict[str, Any]:
        payload_obj: Dict[str, Any] = {}
        try:
            parsed = json.loads(row.payload_json or "{}")
            if isinstance(parsed, dict):
                payload_obj = parsed
        except Exception:
            payload_obj = {}

        result_obj: Optional[Dict[str, Any]] = None
        if row.result_json and row.status == "SUCCEEDED":
            try:
                result_obj = json.loads(row.result_json)
            except Exception:
                result_obj = None

        return {
            "job_id": row.job_id,
            "job_type": row.job_type,
            "status": row.status,
            "stage": row.stage,
            "progress_done": int(row.progress_done),
            "progress_total": int(row.progress_total),
            "frozen_input_sha256": row.frozen_input_sha256,
            "created_at_utc": row.created_at_utc,
            "idempotency_key": row.idempotency_key,
            "validation_verdict": row.validation_verdict,
            "started_at_utc": row.started_at_utc,
            "finished_at_utc": row.finished_at_utc,
            "cancelled_at_utc": row.cancelled_at_utc,
            "result": result_obj,
            "result_sha256": row.result_sha256 if row.status == "SUCCEEDED" else None,
            "error_code": row.error_code,
            "error_message": row.error_message,
            "payload_summary": {
                "symbols": payload_obj.get("symbols"),
                "timeframe": payload_obj.get("timeframe"),
                "market": payload_obj.get("market"),
                "mode": payload_obj.get("mode"),
                "offline_mode": bool(payload_obj.get("offline_mode", False)),
            },
        }

    def enqueue_backfill_job(
        self,
        *,
        symbols: Optional[Sequence[str]] = None,
        market: Optional[str] = None,
        timeframe: str = "1d",
        lookback_days: int = 365,
        offline_mode: bool = False,
        mode: str = "incremental",
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Enqueue a local incremental backfill/scan job (zero network calls; offline-aware)."""
        norm_iv = normalize_snapshot_interval(timeframe)
        norm_market = _normalize_market_filter(market)
        norm_mode = str(mode or "incremental").strip().lower()
        if norm_mode not in ("incremental", "gap_repair", "scan_inventory"):
            raise ValueError(f"Unsupported backfill mode: {mode!r}")

        resolved_symbols: List[str] = []
        seen: set[str] = set()
        if symbols:
            for raw_sym in symbols:
                canon = resolve_symbol_identity(str(raw_sym))["canonical"]
                if canon not in seen:
                    seen.add(canon)
                    resolved_symbols.append(canon)
        else:
            # Prefer symbols that currently have detected missing-day gaps on disk
            inv = self._get_store().get_storage_inventory()
            for grp in inv.get("groups") or []:
                if norm_market and str(grp.get("market") or "").upper() != norm_market:
                    continue
                for gap in grp.get("missing_day_gaps") or []:
                    gsym = str(gap.get("symbol") or "").upper()
                    if gsym and gsym not in seen:
                        seen.add(gsym)
                        resolved_symbols.append(gsym)
            if not resolved_symbols:
                for core_sym in DEFAULT_CORE_WATCH_UNIVERSE:
                    info = _infer_instrument_info(core_sym)
                    if norm_market and info["market"] != norm_market:
                        continue
                    if core_sym not in seen:
                        seen.add(core_sym)
                        resolved_symbols.append(core_sym)

        clean_payload: Dict[str, Any] = {
            "symbols": resolved_symbols,
            "market": norm_market or "ALL",
            "timeframe": norm_iv,
            "lookback_days": max(1, min(int(lookback_days), 3650)),
            "offline_mode": bool(offline_mode),
            "mode": norm_mode,
        }
        job_type = "data_backfill"
        frozen_sha = compute_frozen_input_sha256(job_type, clean_payload)
        idem_key = (idempotency_key or "").strip() or None

        self._ensure_jobs_table()
        db = self._open_session()
        try:
            if idem_key is not None:
                existing = (
                    db.query(LocalResearchJob)
                    .filter(LocalResearchJob.idempotency_key == idem_key)
                    .first()
                )
                if existing is not None:
                    if existing.frozen_input_sha256 != frozen_sha:
                        raise ValueError("IDEMPOTENCY_KEY_CONFLICT")
                    out = self._serialize_job_row(existing)
                    out["reused"] = True
                    out["offline_mode"] = bool(offline_mode)
                    out["network_deferred"] = existing.status == "QUEUED_OFFLINE_WAITING_NETWORK"
                    out["symbols"] = resolved_symbols
                    out["timeframe"] = norm_iv
                    return out

            job_status = (
                "QUEUED_OFFLINE_WAITING_NETWORK" if offline_mode else "QUEUED"
            )
            job_stage = (
                "QUEUED_OFFLINE_WAITING_NETWORK" if offline_mode else "QUEUED_LOCAL_BACKFILL"
            )
            job_id = f"job_{uuid.uuid4().hex[:16]}"
            now_iso = _utc_iso_now()
            rec = LocalResearchJob(
                job_id=job_id,
                job_type=job_type,
                status=job_status,
                stage=job_stage,
                progress_done=0,
                progress_total=max(1, len(resolved_symbols)),
                idempotency_key=idem_key,
                payload_json=json.dumps(clean_payload, ensure_ascii=False),
                frozen_input_sha256=frozen_sha,
                worker_run_id=PROCESS_RUN_ID,
                created_at_utc=now_iso,
            )
            db.add(rec)
            db.commit()
            db.refresh(rec)
            self.data_health.cache.invalidate()
            out = self._serialize_job_row(rec)
            out["reused"] = False
            out["offline_mode"] = bool(offline_mode)
            out["network_deferred"] = bool(offline_mode)
            out["symbols"] = resolved_symbols
            out["timeframe"] = norm_iv
            return out
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def list_jobs(
        self,
        *,
        status: Optional[str] = None,
        job_type: Optional[str] = None,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """List active and recent local background jobs ordered newest-first."""
        self._ensure_jobs_table()
        db = self._open_session()
        try:
            q = db.query(LocalResearchJob)
            if status and status.strip():
                q = q.filter(LocalResearchJob.status == status.strip().upper())
            if job_type and job_type.strip():
                q = q.filter(LocalResearchJob.job_type == job_type.strip())
            total = int(q.count())
            rows = (
                q.order_by(LocalResearchJob.id.desc())
                .limit(max(1, min(int(limit), 200)))
                .all()
            )
            items = [self._serialize_job_row(r) for r in rows]

            all_rows_status = db.query(LocalResearchJob.status).all()
            counts = {
                "QUEUED": 0,
                "RUNNING": 0,
                "QUEUED_OFFLINE_WAITING_NETWORK": 0,
                "SUCCEEDED": 0,
                "FAILED": 0,
                "CANCELLED": 0,
            }
            for (st_val,) in all_rows_status:
                key = str(st_val or "").upper()
                if key in counts:
                    counts[key] += 1

            return {
                "items": items,
                "total": total,
                "count": len(items),
                "active_count": (
                    counts["QUEUED"]
                    + counts["RUNNING"]
                    + counts["QUEUED_OFFLINE_WAITING_NETWORK"]
                ),
                "queued_count": counts["QUEUED"],
                "queued_offline_count": counts["QUEUED_OFFLINE_WAITING_NETWORK"],
                "running_count": counts["RUNNING"],
                "succeeded_count": counts["SUCCEEDED"],
                "failed_count": counts["FAILED"],
                "cancelled_count": counts["CANCELLED"],
            }
        finally:
            db.close()

    def cancel_job(self, job_id: str) -> Dict[str, Any]:
        """Cancel a queued, running, or offline-deferred local background job cleanly."""
        self._ensure_jobs_table()
        jm = self._get_job_manager()
        if job_id in jm.active_job_ids() and self._session_factory is None:
            result = jm.cancel_job(job_id)
            self.data_health.cache.invalidate()
            return result

        db = self._open_session()
        try:
            row = db.query(LocalResearchJob).filter(LocalResearchJob.job_id == job_id).first()
            if row is None:
                raise LookupError("JOB_NOT_FOUND")
            if row.status == "CANCELLED":
                return {
                    "job_id": job_id,
                    "status": "CANCELLED",
                    "previous_status": "CANCELLED",
                    "cancelled_at_utc": row.cancelled_at_utc or _utc_iso_now(),
                }
            if row.status in _TERMINAL_STATUSES:
                raise ValueError("JOB_ALREADY_TERMINAL")

            prev_status = str(row.status)
            now_iso = _utc_iso_now()
            updated = (
                db.query(LocalResearchJob)
                .filter(
                    LocalResearchJob.job_id == job_id,
                    LocalResearchJob.status.in_(tuple(_CANCELLABLE_STATUSES)),
                )
                .update(
                    {
                        LocalResearchJob.status: "CANCELLED",
                        LocalResearchJob.stage: "CANCELLED",
                        LocalResearchJob.cancelled_at_utc: now_iso,
                        LocalResearchJob.finished_at_utc: now_iso,
                        LocalResearchJob.result_json: None,
                        LocalResearchJob.result_sha256: None,
                    },
                    synchronize_session=False,
                )
            )
            db.commit()
            if updated == 0:
                refreshed = db.query(LocalResearchJob).filter(LocalResearchJob.job_id == job_id).first()
                if refreshed is not None and refreshed.status == "CANCELLED":
                    return {
                        "job_id": job_id,
                        "status": "CANCELLED",
                        "previous_status": prev_status,
                        "cancelled_at_utc": refreshed.cancelled_at_utc or now_iso,
                    }
                raise ValueError("JOB_ALREADY_TERMINAL")
            self.data_health.cache.invalidate()
            return {
                "job_id": job_id,
                "status": "CANCELLED",
                "previous_status": prev_status,
                "cancelled_at_utc": now_iso,
            }
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
