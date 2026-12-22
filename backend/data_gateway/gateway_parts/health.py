"""Provider health registry and database telemetry."""

import os
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict

from sqlalchemy import func

from database import engine
from models.market import DataSourceHealth

from .common import _BG_PERSIST_EXECUTOR, _HEALTH_DB_WRITE_THROTTLE_SEC, _health_write_lock, logger
from .persistence import _get_dialect_insert
from .sources import _sources


class ProviderHealthRegistry:
    """Thread-safe in-memory provider telemetry complementing SQLAlchemy DataSourceHealth."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stats: Dict[str, Dict[str, Any]] = {}

    def record(
        self,
        source_name: str,
        latency_ms: float,
        success: bool,
        err_msg: str = "",
        was_fallback: bool = False,
    ) -> float:
        with self._lock:
            entry = self._stats.setdefault(
                source_name,
                {
                    "success_count": 0,
                    "failure_count": 0,
                    "fallback_triggers": 0,
                    "total_latency_ms": 0.0,
                    "avg_latency_ms": 0.0,
                    "last_error": None,
                },
            )
            if success:
                entry["success_count"] += 1
            else:
                entry["failure_count"] += 1
                entry["last_error"] = (err_msg or "Provider error")[:250]
            if was_fallback:
                entry["fallback_triggers"] += 1
            entry["total_latency_ms"] += max(0.0, float(latency_ms))
            total = entry["success_count"] + entry["failure_count"]
            entry["avg_latency_ms"] = round(entry["total_latency_ms"] / total, 2) if total > 0 else 0.0
            return round((entry["success_count"] / total) * 100.0, 2) if total > 0 else 100.0

    def snapshot(self) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            return {k: dict(v) for k, v in self._stats.items()}


class HealthMixin:
    def _is_read_only_db_guard(self) -> bool:
        return os.environ.get("QP_DB_READ_ONLY_GUARD", "").strip().lower() in ("1", "true", "yes")

    def _should_defer_db_write(self) -> bool:
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return False
        import database as _db_mod

        active_eng = getattr(_db_mod, "engine", engine)
        return getattr(active_eng.dialect, "name", "") != "sqlite"

    # ------------------------------------------------------------------
    # Telemetry (H10: UPPERCASE HEALTHY/DEGRADED, fixes first-failure error_count=None bug)
    # ------------------------------------------------------------------
    def _write_health_to_db(
        self,
        source_name: str,
        status_val: str,
        clean_latency: float,
        success_rate: float,
        initial_err_count: int,
        now_naive: datetime,
        details_val: str,
        success: bool,
    ) -> None:
        _sources().ensure_market_tables()
        with _health_write_lock:
            db = _sources().SessionLocal()
            try:
                dialect_insert = _get_dialect_insert(db)
                if dialect_insert is not None:
                    table = DataSourceHealth.__table__
                    stmt = dialect_insert(table).values(
                        source_name=source_name,
                        status=status_val,
                        latency_ms=clean_latency,
                        success_rate=success_rate,
                        error_count=initial_err_count,
                        last_sync_at=now_naive,
                        details=details_val,
                    )
                    update_fields: Dict[str, Any] = {
                        "status": stmt.excluded.status,
                        "latency_ms": stmt.excluded.latency_ms,
                        "success_rate": stmt.excluded.success_rate,
                        "last_sync_at": stmt.excluded.last_sync_at,
                        "details": stmt.excluded.details,
                    }
                    if not success:
                        update_fields["error_count"] = (
                            func.coalesce(table.c.error_count, 0) + 1
                        )
                    stmt = stmt.on_conflict_do_update(
                        index_elements=["source_name"],
                        set_=update_fields,
                    )
                    db.execute(stmt)
                else:
                    record = db.query(DataSourceHealth).filter_by(source_name=source_name).first()
                    if not record:
                        record = DataSourceHealth(
                            source_name=source_name,
                            status=status_val,
                            latency_ms=clean_latency,
                            success_rate=success_rate,
                            error_count=initial_err_count,
                            last_sync_at=now_naive,
                            details=details_val,
                        )
                        db.add(record)
                    else:
                        record.status = status_val
                        record.latency_ms = clean_latency
                        record.success_rate = success_rate
                        record.last_sync_at = now_naive
                        record.details = details_val
                        if not success:
                            record.error_count = int(record.error_count or 0) + 1
                db.commit()
            except Exception as exc:
                logger.error("Error saving data source health for %s: %s", source_name, exc)
                db.rollback()
            finally:
                db.close()

    def _record_health(
        self,
        source_name: str,
        latency_ms: float,
        success: bool,
        err_msg: str = "",
        was_fallback: bool = False,
    ) -> None:
        success_rate = self.health_registry.record(
            source_name,
            latency_ms=latency_ms,
            success=success,
            err_msg=err_msg,
            was_fallback=was_fallback,
        )
        if self._is_read_only_db_guard():
            return
        now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
        clean_latency = round(max(0.0, float(latency_ms)), 2)
        status_val = "HEALTHY" if success else "DEGRADED"
        details_val = "Operational" if success else (err_msg or "Provider error")[:250]
        initial_err_count = 0 if success else 1

        if self._should_defer_db_write():
            now_mono = time.monotonic()
            last_ts = self._health_db_last_write.get(source_name, 0.0)
            if success and (now_mono - last_ts) < _HEALTH_DB_WRITE_THROTTLE_SEC:
                return
            self._health_db_last_write[source_name] = now_mono
            _BG_PERSIST_EXECUTOR.submit(
                self._write_health_to_db,
                source_name,
                status_val,
                clean_latency,
                success_rate,
                initial_err_count,
                now_naive,
                details_val,
                success,
            )
            return

        self._write_health_to_db(
            source_name,
            status_val,
            clean_latency,
            success_rate,
            initial_err_count,
            now_naive,
            details_val,
            success,
        )
